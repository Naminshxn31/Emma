#!/usr/bin/env python3
"""Watch the robot through the ceremony and say, in Thai, the moment something needs a person.

    python scripts/ceremony_watch.py                         # the robot at 192.168.79.4 (staff API :8003 + adb :5555; reserved in the Linksys 27 Nov)
    python scripts/ceremony_watch.py --robot 192.168.79.4 --every 3
    python scripts/ceremony_watch.py --replay data.jsonl      # the log rows of a day, through the same rules (no robot)

Owner 27 Nov 2026 (asked whether Claude could run the robot on the day; agreed instead: "ทำเลย แล้วมาดูตอนซ้อมเป็นยังไง"):
Claude watches beside the staff -- it does not press anything. One line per thing worth a look, prefixed `!` (needs a
person now) or `.` (worth knowing). Two sources, both READ-ONLY:
* the staff API's /ceremony/state (the cards page's own poll; the cookie is derived from EVENT_CONTROL_KEY in .env,
  never printed): the robot page, the ceremony app, the hall screen, the internet, card 2, failed order steps;
* the robot's turn log of today (adb, `tail -c +N` of data/logs/<date>.jsonl): a line not said, a film that failed,
  the globe without music, lights/curtains that did not go, a walk that did not arrive, the Live call dropping for
  something other than the 2-minute idle close (1008), a mic sending pure zeros, the uplink dropping mic frames.
Nothing here writes to the robot, presses a card or prints anybody's words (the log's heard/said are never read out).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADB = ROOT / ".tmp" / "android-toolchain" / "sdk" / "platform-tools" / "adb.exe"
LOGS = "/data/local/emma-server/code/data/logs"
#: consecutive mic reports of pure zeros before it is said (each report covers a few seconds)
SILENT_REPORTS = 3
#: the Live API closes an idle socket every ~2 min with 1008 and the call resumes by itself: not a fault
IDLE_CLOSE = 1008


def _env() -> dict:
    out = {}
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


# ---- the rules (pure: tests/test_ceremony_watch.py) ------------------------------------------------------------------

def _g(d, *path, default=None):
    for p in path:
        if not isinstance(d, dict):
            return default
        d = d.get(p)
    return default if d is None else d


def state_alerts(prev: dict | None, cur: dict) -> list[str]:
    """What changed in /ceremony/state worth saying. `prev` None = the first look (says what is wrong now)."""
    out: list[str] = []
    p = prev or {}

    def flip(path, bad_when, bad_msg, good_msg=None):
        now, before = _g(cur, *path), _g(p, *path)
        if prev is None:
            if now == bad_when:
                out.append("! " + bad_msg)
            return
        if now == before:
            return
        if now == bad_when:
            out.append("! " + bad_msg)
        elif before == bad_when and good_msg:
            out.append(". " + good_msg)

    flip(("face", "connected"), False, "หน้าหุ่นไม่ได้ต่อกับเซิร์ฟเวอร์ (แอปบนหุ่นปิด/ค้าง?)", "หน้าหุ่นต่อแล้ว")
    if prev is not None and _g(cur, "mode", "ceremony_app") != _g(p, "mode", "ceremony_app"):
        out.append(". แอป Emma Ceremony " + ("เปิดแล้ว (โหมดพิธี)" if _g(cur, "mode", "ceremony_app") else "ปิดแล้ว"))
    if "screen_link" in cur or "screen_link" in p:
        flip(("screen_link", "connected"), False, "จอใหญ่ไม่ได้เชื่อม — กด 'เปิดจอใหญ่' แล้วรอแถวเขียว", "จอใหญ่เชื่อมแล้ว")
        if _g(cur, "screen_link", "connected") and _g(cur, "screen_link", "aloud") == 0 and \
                (prev is None or _g(p, "screen_link", "aloud") != 0):
            out.append("! จอใหญ่เชื่อมแต่ไม่มีเสียง")
    level, before = _g(cur, "net", "level"), _g(p, "net", "level")
    if level == "offline" and (prev is None or before != "offline"):
        out.append("! เน็ตหลุด — ห้ามกดการ์ด 6 (จบพิธี) จนเน็ตกลับ")
    elif prev is not None and before == "offline" and level not in ("offline", None):
        out.append(". เน็ตกลับแล้ว")
    for key, label in (("paused_th", "การ์ด 2"), ("gone_th", "การ์ด 2"), ("mic_th", "ไมค์"), ("redial_th", "สาย")):
        now = _g(cur, "follow", key)
        if now and now != _g(p, "follow", key):
            out.append("! %s: %s" % (label, now))
    for w in _g(cur, "mode", "warnings", default=[]) or []:
        text = w if isinstance(w, str) else (w.get("th") or w.get("text") if isinstance(w, dict) else None)
        if text and text not in [x if isinstance(x, str) else (x.get("th") or x.get("text"))
                                 for x in (_g(p, "mode", "warnings", default=[]) or [])]:
            out.append("! " + str(text))
    seen = _failed_marks(p)
    for key, (label, why) in _failed_marks(cur).items():
        if key not in seen:
            out.append("! ขั้น %s ไม่สำเร็จ: %s — %s" % (key, label, why))
    return out


def _failed_marks(state: dict) -> dict:
    out = {}
    for sc in _g(state, "order", "scenes", default=[]) or []:
        for st in sc.get("steps") or []:
            m = st.get("mark") or {}
            if m.get("state") == "failed":
                out["%s.%s@%s" % (sc.get("n"), st.get("i"), m.get("at"))] = (
                    (st.get("label_th") or st.get("do") or "")[:60], (m.get("error_th") or m.get("error") or "?")[:120])
    return {k.split("@")[0] + "@" + k.split("@")[1]: v for k, v in out.items()}


class LogRules:
    """One turn-log row at a time -> lines to say. Holds the little memory a streak needs."""

    def __init__(self):
        self.silent = 0
        self.said_silent = False

    def row(self, r: dict) -> list[str]:
        e, out = r.get("event"), []
        if e == "event_order" and r.get("do") == "lights_confirm" and r.get("ok") is False:
            out.append(". Emma ไม่ได้พูดยืนยัน (%s) เอง: %s — ทีมงานกดบทนั้นเองได้" % (r.get("cue"), r.get("error")))
        elif e == "event_order" and r.get("ok") is False and r.get("error") not in (None, "not_ready"):
            out.append("! กดขั้น %s.%s (%s) ไม่สำเร็จ: %s" % (r.get("n"), r.get("i"), r.get("do"), r.get("error")))
        elif e == "event_cue":
            if r.get("ok") is False:
                out.append("! บท %s ไม่ได้พูด: %s" % (r.get("id"), r.get("error") or r.get("why") or "?"))
            elif r.get("clip") and r.get("clip_ok") is False:
                out.append("! วิดีโอหลังบท %s ไม่ขึ้น: %s" % (r.get("id"), r.get("clip_error") or "?"))
        elif e == "event_clip":
            ph = r.get("phase")
            if ph == "failed":
                out.append("! วิดีโอ %s ไม่ได้เล่น: %s" % (r.get("clip"), r.get("why") or "?"))
            elif ph == "playing":
                out.append(". วิดีโอ %s กำลังเล่น (Emma เงียบจนจบ)" % r.get("clip"))
            elif ph == "ended":
                out.append(". วิดีโอ %s จบแล้ว" % r.get("clip"))
        elif e == "globe_clip" and r.get("op") == "play":
            if r.get("ok") is False:
                out.append("! ลูกโลกไม่เล่น: %s" % (r.get("error") or r.get("why") or "?"))
            elif r.get("sound") is False:
                out.append("! ลูกโลกเล่นแล้วแต่ไม่มีเพลง — จอใหญ่ไม่ได้เชื่อม")
        elif e == "ceremony_lights" and r.get("state") not in ("done", None):
            out.append("! ไฟ (%s) สั่งไม่ครบ: %s %s/%s" % (r.get("moment"), r.get("state"), r.get("done"), r.get("of")))
        elif e == "ceremony_curtains" and r.get("ok") is False and r.get("error") is None:
            out.append("! ม่านส่งไม่ออก %s/%s — เปิดม่านเอง" % (r.get("done"), r.get("of")))
        elif e == "event_tour" and r.get("phase") == "lights_check" and r.get("answering") != r.get("of"):
            out.append("! ไฟบางตัวไม่ตอบ (%s/%s)" % (r.get("answering"), r.get("of")))
        elif e == "event_walk" and r.get("phase") == "end" and r.get("state") != "arrived":
            out.append("! เดินไป %s ไม่ถึง: %s" % (r.get("spot"), r.get("state")))
        elif e == "upstream_closed" and r.get("code") != IDLE_CLOSE:
            out.append("! สาย Gemini หลุด (code %s, %s) — ต่อใหม่เองอยู่" % (r.get("code"), r.get("stage")))
        elif e == "reply_stall":
            out.append("! Gemini ไม่ตอบ (ขั้น %s)" % r.get("stage"))
        elif e == "net_state" and r.get("state") == "offline":
            out.append("! เน็ตหลุด (%s)" % r.get("reason"))
        elif e == "mic_queue_full":
            out.append("! อัปลิงก์ค้าง — ทิ้งเสียงไมค์ที่ค้าง (การเดินไม่ถูกบล็อก)")
        elif e == "room_screen" and r.get("ok") is False and r.get("by") != "boot":
            out.append("! สั่งจอใหญ่ (%s) ไม่สำเร็จ: %s" % (r.get("action"), r.get("error")))
        elif e == "session_end" and r.get("reason") not in ("browser_closed", "stop", "idle", "idle_timeout", None):
            out.append(". สายจบ: %s" % r.get("reason"))
        if e == "mic_report":
            if r.get("verdict") == "DIGITAL SILENCE":
                self.silent += 1
                if self.silent >= SILENT_REPORTS and not self.said_silent:
                    self.said_silent = True
                    out.append("! ไมค์ส่งแต่ความเงียบ (ศูนย์ล้วน) — ตัวรับไมค์ไร้สายเสียบอยู่แต่ตัวส่งปิด?")
            else:
                if self.said_silent:
                    out.append(". ไมค์มีเสียงแล้ว")
                self.silent, self.said_silent = 0, False
        return out


# ---- the robot -----------------------------------------------------------------------------------------------------

def _state(robot: str, cookie: str) -> dict | None:
    req = urllib.request.Request("http://%s:8003/ceremony/state?watch=1" % robot, headers={"Cookie": "emma_event=" + cookie})
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.load(r)
    except Exception:                                    # noqa: BLE001 -- said as "not answering"
        return None


def _adb(serial: str, cmd: str) -> bytes | None:
    try:
        out = subprocess.run([str(ADB), "-s", serial, "exec-out", "su 0 sh -c '%s'" % cmd], capture_output=True,
                             timeout=8)
    except Exception:                                    # noqa: BLE001
        return None
    return out.stdout if out.returncode == 0 else None


def _say(line: str) -> None:
    print("%s %s" % (datetime.now().strftime("%H:%M:%S"), line), flush=True)


def watch(robot: str, serial: str, every: float) -> None:
    env = _env()
    key = env.get("EVENT_CONTROL_KEY", "")
    if not key:
        raise SystemExit("EVENT_CONTROL_KEY is not in .env")
    cookie = hmac.new(key.encode("utf-8"), b"emma-event-v1", hashlib.sha256).hexdigest()
    rules, prev, offset, log_day, down = LogRules(), None, None, None, 0
    _say(". เริ่มเฝ้า %s (อ่านอย่างเดียว ไม่กดอะไร)" % robot)
    while True:
        cur = _state(robot, cookie)
        if cur is None:
            down += 1
            if down == 2:
                _say("! หุ่น/เซิร์ฟเวอร์ไม่ตอบ (:8003) — Wi-Fi หลุด หรือเซิร์ฟเวอร์กำลังรีสตาร์ต")
        else:
            if down >= 2:
                _say(". หุ่นตอบแล้ว")
            down = 0
            for line in state_alerts(prev, cur):
                _say(line)
            prev = cur
        # the turn log of today, from where we left it (the robot's clock is China's: the file is named by Thai time)
        day = datetime.now().strftime("%Y-%m-%d")
        path = "%s/%s.jsonl" % (LOGS, day)
        if day != log_day:
            log_day, offset = day, None
        offset = _read_log(serial, path, offset, rules)
        time.sleep(every)


def _log_size(raw: bytes | None) -> int | None:
    """The size `wc -c` gave, or None when adb gave nothing we can read (a timeout on a slow Wi-Fi is not an empty file:
    rehearsal 27 Nov 10:16, a failed read set the place to 0 and the whole morning's log was said again as news)."""
    if raw is None:
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def _read_log(serial: str, path: str, offset: int | None, rules) -> int | None:
    """Say what the log gained since `offset`; returns the new place (unchanged when the robot could not be read)."""
    n = _log_size(_adb(serial, "wc -c < %s 2>/dev/null" % path))
    if n is None:
        return offset
    if offset is None:
        return n                                         # (start at the end: what already happened is not news)
    if n < offset:
        return n                                         # (a new file: the day turned over)
    if n > offset:
        chunk = _adb(serial, "tail -c +%d %s" % (offset + 1, path))
        if chunk:
            offset += len(chunk)
            for raw in chunk.decode("utf-8", "replace").splitlines():
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                for line in rules.row(r):
                    _say(line)
    return offset


def replay(path: Path) -> None:
    rules = LogRules()
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        for line in rules.row(r):
            print("%s %s" % (r.get("t"), line))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--robot", default="192.168.79.4")
    ap.add_argument("--serial", default=None, help="adb serial (default <robot>:5555)")
    ap.add_argument("--every", type=float, default=3.0)
    ap.add_argument("--replay", type=Path, default=None, help="a day's turn log: run the log rules over it, offline")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.replay:
        replay(a.replay)
        return 0
    watch(a.robot, a.serial or "%s:5555" % a.robot, a.every)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
