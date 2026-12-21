#!/usr/bin/env python3
"""
The scan booth's update site, from this PC (owner 8 Dec 2026: "อัพเดทผ่านไวไฟ จะได้ไม่ต้องลงไปที่ตู้หลายรอบ").

    .venv\\Scripts\\python scripts/pack_scan_booth.py --update --publish   # build the update and put it online
    .venv\\Scripts\\python scripts/pack_scan_booth.py --seen               # what each booth runs, as it last said
    .venv\\Scripts\\python scripts/booth_update_site.py --link             # the link for a booth's first install

The site is tools/booth-update-site/worker.js, a Cloudflare Worker (site.json: its name, address and KV), deployed with
wrangler (logged in once on this PC: `npx wrangler login`). `publish` stages it in .tmp/booth-update-site/ with the two
files the booths ask for -- latest.json (the update's signed manifest) and the zip -- and the sha256 of the download
token (booth_update.download_token, from this PC's GUEST_SYNC_KEY), deploys, then checks the live site serves exactly
this version. The booths (scripts/booth_run.py) pick it up within 10 minutes and install it when nobody is at them.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "tools" / "booth-update-site"
STAGE = ROOT / ".tmp" / "booth-update-site"


def _upd():
    spec = importlib.util.spec_from_file_location("booth_update_for_site", ROOT / "scripts" / "booth_update.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def site() -> dict:
    return json.loads((SITE / "site.json").read_text(encoding="utf-8"))


def guest_key() -> str:
    from dotenv import dotenv_values

    key = (dotenv_values(ROOT / ".env").get("GUEST_SYNC_KEY") or "").strip()
    if not key:
        raise SystemExit("ตั้ง GUEST_SYNC_KEY ใน .env ของเครื่องนี้ก่อน (กุญแจเดียวกับตู้)")
    return key


def wrangler() -> list[str]:
    """How to run wrangler here: WRANGLER_JS, the check-in site's own copy beside this repo, or npx."""
    js = os.getenv("WRANGLER_JS", "").strip()
    sibling = ROOT.parent / "embassy-world-agent-preview" / "node_modules" / "wrangler" / "bin" / "wrangler.js"
    node = shutil.which("node")
    for path in (Path(js) if js else None, sibling):
        if path is not None and path.is_file() and node:
            return [node, str(path)]
    npx = shutil.which("npx")
    if npx:
        return (["cmd", "/c", npx] if npx.lower().endswith((".cmd", ".bat")) else [npx]) + ["--yes", "wrangler@4"]
    raise SystemExit("ไม่พบ wrangler (Node.js) — ลง Node.js แล้ว npx wrangler login ครั้งแรก")


def link(key: str | None = None) -> str:
    """The zip with the token in the link: opened once on a booth PC's browser for its first install (a booth that
    has booth_run.py asks with the token in a header)."""
    return site()["url"] + "emma-scan-booth-update.zip?t=" + _upd().download_token(key or guest_key())


def publish(zip_path: Path, manifest: dict, key: str | None = None) -> None:
    upd, conf, key = _upd(), site(), key or guest_key()
    if not upd.verify(manifest, key):
        raise SystemExit("ชุดอัปเดตนี้ไม่ได้เซ็นด้วย GUEST_SYNC_KEY ของเครื่องนี้ — ไม่ขึ้นเว็บ")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    (STAGE / "public").mkdir(parents=True)
    shutil.copy2(SITE / "worker.js", STAGE / "worker.js")
    (STAGE / "public" / upd.REMOTE_MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    shutil.copy2(zip_path, STAGE / "public" / upd.REMOTE_ZIP)
    config = {
        "name": conf["name"], "main": "worker.js", "compatibility_date": conf["compatibility_date"],
        "workers_dev": True,
        "assets": {"directory": "./public", "binding": "ASSETS", "run_worker_first": True},
        "vars": {"TOKEN_SHA256": hashlib.sha256(upd.download_token(key).encode("ascii")).hexdigest()},
        "kv_namespaces": [{"binding": "SEEN", "id": conf["kv_seen"]}],
    }
    (STAGE / "wrangler.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    print("ขึ้นเว็บอัปเดตตู้: %s (%s)" % (conf["url"], upd.label(manifest)), flush=True)
    done = subprocess.run(wrangler() + ["deploy"], cwd=STAGE)
    if done.returncode != 0:
        raise SystemExit("wrangler deploy ไม่สำเร็จ — ดูข้อความด้านบน (ครั้งแรกบนเครื่องนี้: npx wrangler login)")
    last = "ยังเป็นรุ่นก่อน"
    for wait in (2, 4, 8, 15, 30):
        try:
            if upd.remote_manifest(conf["url"], key)["sig"] == manifest["sig"]:
                print("เว็บอัปเดตเสิร์ฟรุ่นนี้แล้ว — ตู้จะโหลดภายใน 10 นาที และติดตั้งเองเมื่อไม่มีแขก 2 นาที")
                return
        except Exception as exc:  # noqa: BLE001 -- a new Worker's address takes a moment to answer
            last = "%s: %s" % (type(exc).__name__, exc)
        time.sleep(wait)
    raise SystemExit("ขึ้นเว็บแล้ว แต่ยังอ่านรุ่นใหม่จากเว็บไม่ได้ (%s) — ลอง --seen อีกครั้งในอีกสักครู่" % last)


STATES = {
    "ok": "รุ่นล่าสุดแล้ว", "starting": "เพิ่งเปิดตู้", "refused": "ไฟล์บนเว็บใช้กับตู้นี้ไม่ได้ (ดูหน้าต่างตู้)",
    "offline": "เพิ่งต่อเว็บได้อีกครั้ง",
    "waiting": "โหลดรุ่น %s แล้ว รอไม่มีแขกเพื่อติดตั้ง", "updated": "ติดตั้งรุ่น %s แล้ว",
    "needs-kit": "รุ่น %s ต้องลงชุดเต็ม (USB) — ตู้ไม่เปลี่ยน", "held": "รุ่น %s ถูก undo ไว้ — รอรุ่นใหม่กว่า",
    "failed": "ติดตั้งรุ่น %s ไม่สำเร็จ — ใช้รุ่นเดิม (ดูหน้าต่างตู้)", "error": "ผิดพลาด %s",
}


def say_state(state: str) -> str:
    head, _, code = (state or "").partition(":")
    words = STATES.get(head)
    if words is None:
        return state or "?"
    return words % code if "%s" in words else words


def seen(key: str | None = None) -> int:
    """Each booth's last word: its version against the site's, what it was doing, how long ago."""
    upd, conf, key = _upd(), site(), key or guest_key()
    req = urllib.request.Request(conf["url"] + "seen", headers={"Authorization": "Bearer " + upd.download_token(key),
                                                                "User-Agent": "emma-scan-booth"})
    with urllib.request.urlopen(req, timeout=20) as r:
        stations = json.loads(r.read() or b"{}")
    try:
        latest = upd.remote_manifest(conf["url"], key)
        print("บนเว็บ: %s" % upd.label(latest))
    except Exception as exc:  # noqa: BLE001
        latest = None
        print("บนเว็บ: อ่านไม่ได้ (%s)" % exc)
    if not stations:
        print("ยังไม่มีตู้ไหนถามเว็บอัปเดต (ตู้ที่ลงรุ่นมีอัปเดตอัตโนมัติแล้วจะขึ้นที่นี่ภายใน 1 นาทีหลังเปิด)")
        return 0
    now = datetime.now(timezone.utc)
    for name, info in sorted(stations.items()):
        info = info or {}
        code, _, built = str(info.get("have", "")).partition(" ")
        have = upd.label({"code": code, "built": built}) if built else (code or "?")
        try:
            # max(0, ...): this PC's clock a little behind Cloudflare's is not "-1 minutes ago".
            ago = max(0, int((now - datetime.fromisoformat(info["at"].replace("Z", "+00:00"))).total_seconds() // 60))
            when = ("เมื่อครู่" if ago < 1 else "%d นาทีที่แล้ว" % ago if ago < 120
                    else "%d ชม. ที่แล้ว" % (ago // 60) if ago < 2880 else "%d วันที่แล้ว" % (ago // 1440))
        except (KeyError, ValueError, TypeError, AttributeError):
            when = "?"
        mark = "" if latest is None else (" ✓ ตรงกับบนเว็บ" if code == latest.get("code") else " ≠ ยังไม่ใช่รุ่นบนเว็บ")
        print("%s: ตู้รุ่น %s%s · %s · ถามล่าสุด %s" % (name, have, mark, say_state(info.get("state", "")), when))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seen", action="store_true", help="what each booth runs, as it last said")
    ap.add_argument("--link", action="store_true", help="the link for a booth's first install (has the download token)")
    args = ap.parse_args(argv)
    if args.link:
        print(link())
        return 0
    return seen()


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())
