#!/usr/bin/env python3
"""
The scan booth that keeps itself up to date (owner 8 Dec 2026: "อัพเดทผ่านไวไฟ จะได้ไม่ต้องลงไปที่ตู้หลายรอบ").

    start-scan-booth.cmd  ->  python scripts/booth_run.py [booth_app.py's options]

Runs scripts/booth_app.py, unchanged, as a child. Beside it, in a kit (not the repo; not BOOTH_UPDATE_URL=off):

* asks the update site (booth_update.update_url) 30 s after the start and every 10 minutes whether it has a newer
  signed version, and downloads it into .update-inbox/ -- checked there (the signature with this booth's
  GUEST_SYNC_KEY, every file's hash, the Python / packages / model it needs) while guests go on
  (booth_update.fetch_update);
* applies it only when the booth has been quiet for QUIET_S -- no guest in its hands, nobody touching it, the check-in
  kiosk not asking for it (booth_app's /status: `in_use`, `quiet_s`): the booth program stops (as closing its window
  does), booth_update.run applies the zip exactly as update-scan-booth.cmd does (backup first, `undo` after), and the
  booth starts again WITHOUT reopening the screen, which stays on the check-in page. The kiosk asks the booth before
  every hand-over (kiosk.js boothUp), so a guest in those seconds gets their pass, never an error page;
* applies one downloaded earlier before the booth starts at all (the PC was off, the window closed);
* tells the site, on every ask, what it runs and what it is doing (X-Booth-*), for the team upstairs:
  `pack_scan_booth.py --seen`.

Not a kit, or updates off: the booth runs exactly as before. The booth ending by itself (a setting it refuses, Ctrl+C)
ends this too, with its exit code: only an update restarts it. This file is read once per start: an update that changes
it takes effect at the booth's next start, everything else at the restart.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "scripts" / "booth_app.py"
#: The first ask soon after a start (a booth just opened shows upstairs within a minute), then every 10 minutes.
FIRST_S = 30.0
EVERY_S = 600.0
#: Nobody at the booth for this long, and an update may restart it. The kiosk's face question waits 60 s after check-in.
QUIET_S = 120
TICK_S = 5.0
#: The booth program stopping, then its port coming free, at most this long each.
STOP_S = 15.0


def _updater():
    """scripts/booth_update.py (not a package: loaded by its path)."""
    spec = importlib.util.spec_from_file_location("booth_update_for_run", ROOT / "scripts" / "booth_update.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def say(text: str) -> None:
    try:
        print("[อัปเดต %s] %s" % (datetime.now().strftime("%H:%M"), text), flush=True)
    except (OSError, UnicodeError):                  # a console that cannot take it never stops the booth
        pass


def is_kit(root: Path) -> bool:
    return (root / "python" / "python.exe").is_file() and not (root / ".git").exists()


def booth_port(argv) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--port", type=int, default=8771)
    known, _ = ap.parse_known_args(argv)
    return known.port


def booth_status(port: int, timeout: float = 3.0) -> dict | None:
    """booth_app's /status, asked as booth_run (X-Booth-Run: not counted as somebody using the booth). None = no answer."""
    req = urllib.request.Request("http://127.0.0.1:%d/status" % port, headers={"X-Booth-Run": "1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
            return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def is_quiet(status, quiet_s: int = QUIET_S) -> bool:
    """Only a booth that says so: an older booth_app (no `in_use`), or no answer, is never quiet."""
    return (isinstance(status, dict) and status.get("in_use") is False and isinstance(status.get("quiet_s"), int)
            and status["quiet_s"] >= quiet_s)


class Updates(threading.Thread):
    """Asks the update site and downloads; `ready` = (the checked zip, its manifest) for `supervise`. `lock` is held
    while asking and while applying: a download never replaces the zip being applied."""

    def __init__(self, kit: Path, upd, base: str, key: str, station: str, first: float = FIRST_S,
                 every: float = EVERY_S):
        super().__init__(daemon=True, name="booth-updates")
        self.kit, self.upd, self.base, self.key, self.station = kit, upd, base, key, station
        self.first, self.every = first, every
        self.ready: tuple[Path, dict] | None = None
        self.state = "starting"
        self.skip: set[str] = set()                  # versions that failed to apply: not tried again this run
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self._said = None

    def _once(self, key: str, text: str) -> None:
        if key != self._said:
            self._said = key
            say(text)

    def headers(self) -> dict:
        m = self.upd.installed_manifest(self.kit)
        have = "%s %s" % (m.get("code", "?"), m.get("built", "?")) if m else "none"
        return {"X-Booth-Station": self.station[:40], "X-Booth-Have": have, "X-Booth-State": self.state[:200]}

    def run(self) -> None:
        wait = self.first
        while True:
            self.wake.wait(wait)
            self.wake.clear()
            wait = self.every
            try:
                with self.lock:
                    self.ask()
            except Exception as exc:  # noqa: BLE001 -- never the end of the asking
                self.state = "error:%s" % type(exc).__name__
                self._once(self.state, "ถามเว็บอัปเดตไม่สำเร็จ (%s) — ลองใหม่รอบหน้า" % type(exc).__name__)

    def ask(self) -> None:
        upd = self.upd
        try:
            got = upd.fetch_update(self.kit, self.base, self.key, self.headers())
        except upd.Refused as why:
            self.state = "refused"
            self._once("refused:%s" % why, "เว็บอัปเดตมีไฟล์ที่ใช้กับตู้นี้ไม่ได้: %s — ตู้ไม่เปลี่ยน" % why)
            return
        except Exception as exc:  # noqa: BLE001 -- offline, DNS, a timeout, a proxy: the next ask
            if getattr(exc, "code", None) in (401, 403):     # the site is there, and not for this booth's key
                self.state = "refused"
                self._once("key", "เว็บอัปเดตไม่รับกุญแจของตู้นี้ (GUEST_SYNC_KEY ไม่ตรงกับเครื่องที่ขึ้นเว็บ) — ตู้ใช้ได้ตามปกติ แต่ไม่ได้อัปเดต")
                return
            self.state = "offline"
            self._once("offline", "ต่อเว็บอัปเดตไม่ได้ (%s) — ตู้ใช้ได้ตามปกติ ลองใหม่ทุก %d นาที"
                       % (type(exc).__name__, self.every // 60))
            return
        m, what = got["manifest"], got["what"]
        label = upd.label(m)
        if what == "ready" and m["sig"] in self.skip:
            self.state = "failed:%s" % m["code"]
        elif what == "ready":
            self.ready = (got["path"], m)
            self.state = "waiting:%s" % m["code"]
            self._once("ready:%s" % m["sig"], "โหลดรุ่นใหม่แล้ว %s (ตรวจลายเซ็นครบ) — ติดตั้งเองเมื่อไม่มีแขกที่ตู้ %d นาที"
                       % (label, QUIET_S // 60))
        elif what == "runtime":
            self.state = "needs-kit:%s" % m["code"]
            self._once("runtime:%s" % m["sig"], "รุ่นใหม่บนเว็บ %s ต้องการ %s — ต้องลงชุดเต็ม (USB) ตู้ไม่เปลี่ยน"
                       % (label, "; ".join(got.get("problems", []))))
        elif what == "held":
            self.state = "held:%s" % m["code"]
            self._once("held:%s" % m["sig"], "รุ่นบนเว็บ %s ถูกย้อนออกไว้ (undo) — รอรุ่นที่ใหม่กว่า" % label)
        elif what == "older":
            self.state = "ok"
            self._once("older:%s" % m["sig"], "บนเว็บเป็นรุ่นเก่ากว่าตู้นี้ (%s) — ไม่เปลี่ยน" % label)
        else:
            self.state = "ok"
            self._once("same:%s" % m["code"], "ตู้เป็นรุ่นล่าสุดแล้ว: %s" % label)


def _port_free(upd, port: int, within: float = STOP_S) -> bool:
    end = time.monotonic() + within
    while upd.booth_running(port):
        if time.monotonic() > end:
            return False
        time.sleep(0.25)
    return True


def stop_booth(child: subprocess.Popen) -> None:
    """As closing the booth's window does (its store is written to survive that)."""
    child.terminate()
    try:
        child.wait(timeout=STOP_S)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=STOP_S)


def apply_ready(kit: Path, upd, updates: Updates, port: int) -> bool:
    """The booth is stopped: apply `updates.ready` with booth_update.run (its checks, backup and words). True = applied."""
    with updates.lock:
        ready, updates.ready = updates.ready, None
        if ready is None:
            return False
        path, m = ready
        if not _port_free(upd, port):
            say("พอร์ต %d ยังไม่ว่าง — ไม่ติดตั้งรอบนี้ เปิดตู้รุ่นเดิมต่อ" % port)
            updates.ready = ready
            return False
        try:
            done = upd.run(kit, str(path), port=port) == 0
        except upd.Refused as why:
            say("ไม่ได้ติดตั้ง: %s — เปิดตู้รุ่นเดิมต่อ" % why)
            updates.skip.add(m["sig"])
            updates.state = "failed:%s" % m["code"]
            return False
        except Exception as exc:  # noqa: BLE001 -- apply() has put the old files back
            say("ติดตั้งไม่สำเร็จ (%s) — ไฟล์เดิมถูกคืนแล้ว เปิดตู้รุ่นเดิมต่อ" % exc)
            updates.skip.add(m["sig"])
            updates.state = "failed:%s" % m["code"]
            return False
        try:
            path.unlink()
        except OSError:
            pass
        updates.state = "updated:%s" % m["code"]
        return done


def ready_in_inbox(kit: Path, upd, key: str) -> tuple[Path, dict] | None:
    """A zip downloaded before the booth last stopped, still newer than what is installed (and not held)."""
    inbox = kit / upd.INBOX
    zips = sorted(inbox.glob("emma-scan-booth-update-*.zip")) if inbox.is_dir() else []
    if not zips:
        return None
    picked = upd.choose(zips, key, explicit=False)
    if picked is None:
        return None
    path, m = picked
    old = upd.installed_manifest(kit)
    if (m["sig"] in upd.held(kit) or (old is not None and (m["sig"] == old.get("sig") or m["code"] == old.get("code")
                                                           or upd._built(m) < upd._built(old)))):
        upd.clear_inbox(kit)
        return None
    return picked


def watch(child: subprocess.Popen, updates: Updates, port: int, quiet_s: int, tick: float) -> str:
    """'exited' (the booth ended by itself) or 'update' (stopped here, quiet, with an update ready)."""
    while True:
        try:
            child.wait(timeout=tick)
            return "exited"
        except subprocess.TimeoutExpired:
            pass
        if updates.ready is None or not is_quiet(booth_status(port), quiet_s):
            continue
        say("ไม่มีแขกที่ตู้ — หยุดตู้เพื่อติดตั้ง %s (ไม่กี่วินาที จอหน้าเช็กอินไม่ปิด)" % updates.upd.label(updates.ready[1]))
        stop_booth(child)
        return "update"


def supervise(argv: list[str], kit: Path = ROOT, *, python: str = sys.executable, app: Path = APP,
              first: float = FIRST_S, every: float = EVERY_S, quiet_s: int = QUIET_S, tick: float = TICK_S) -> int:
    cmd = [python, str(app), *argv]
    upd = _updater()
    base = upd.update_url(kit) if is_kit(kit) else None
    key = upd.guest_key(kit) if base else ""
    if not (base and key):
        child = subprocess.Popen(cmd)                # the booth as before
        try:
            return child.wait()
        except KeyboardInterrupt:                    # it got the Ctrl+C too, and stops by itself
            try:
                return child.wait(timeout=STOP_S) or 0
            except subprocess.TimeoutExpired:
                stop_booth(child)
                return 0
    port = booth_port(argv)
    station = upd.env_value(kit, "BOOTH_STATION") or "booth-1"
    say("เปิดอยู่ — ตู้ถามรุ่นใหม่จาก %s ทุก %d นาที แล้วติดตั้งเองตอนไม่มีแขก %d นาที (ปิดได้: BOOTH_UPDATE_URL=off ใน .env)"
        % (base.split("/")[2], int(every // 60) or 1, quiet_s // 60 or 1))
    updates = Updates(kit, upd, base, key, station, first, every)
    if not upd.booth_running(port):
        try:
            updates.ready = ready_in_inbox(kit, upd, key)
        except Exception:  # noqa: BLE001 -- a bad leftover never keeps the booth from opening
            updates.ready = None
        if updates.ready is not None:
            say("มีรุ่นใหม่ที่โหลดไว้แล้ว %s — ติดตั้งก่อนเปิดตู้" % upd.label(updates.ready[1]))
            apply_ready(kit, upd, updates, port)
    extra: list[str] = []
    child = None
    try:
        while True:
            child = subprocess.Popen(cmd + extra)
            if not updates.is_alive():
                updates.start()
            if watch(child, updates, port, quiet_s, tick) != "update":
                return child.returncode
            apply_ready(kit, upd, updates, port)
            # The screen the first run opened is still on the check-in page: not reopened over it.
            extra = [a for a in ("--no-open", "--restarted") if a not in argv]
            updates.wake.set()                       # what it runs now, upstairs within seconds
    except KeyboardInterrupt:
        # Ctrl+C reached the booth too, and it stops by itself.
        if child is not None:
            try:
                child.wait(timeout=STOP_S)
            except subprocess.TimeoutExpired:
                stop_booth(child)
            return child.returncode or 0
        return 0


def main(argv=None) -> int:
    return supervise(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())
