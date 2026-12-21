#!/usr/bin/env python3
"""
The project computer's copy of the booth's guests (app/guest_archive.py): the door the booth sends to, and the
staff's view of what is kept.

    python scripts/guest_archive.py              # open the door (HTTPS, port 8005) -- start-guest-archive.cmd
    python scripts/guest_archive.py check        # this computer ready? (key, certificate, folder, the address to give the booth)
    python scripts/guest_archive.py list         # who is kept, in this terminal only
    python scripts/guest_archive.py purge        # remove what is past its consent now (the door does it hourly)
    python scripts/guest_archive.py revoke "<name>" [--consent-at <time>]
                                                 # a withdrawal told to the staff here, not at a booth (or a booth
                                                 # that is gone): the folder goes, and a late copy is refused

The booth's .env then needs one line: GUEST_ARCHIVE_URL=https://<this computer's ip>:8005. The key and the certificate
pin are the ones it already has for the robot (GUEST_SYNC_KEY, certs/lan-cert.pem).

Owner, 29 Nov 2026: "ให้ส่งมาที่เครื่องนี้ด้วย จะได้เก็บไว้ด้วย". Only guests who agreed to notice v3 or later
(consent.ARCHIVE_VERSIONS) are ever sent or kept here.
"""
from __future__ import annotations

import argparse
import asyncio
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import consent, guest_archive, guest_archive_server  # noqa: E402


def _addresses() -> list[str]:
    """This computer's IPv4 addresses on a LAN, for the line the booth's .env needs."""
    out = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in out:
                out.append(ip)
    except OSError:
        pass
    return out


def check(port: int) -> int:
    bad = 0

    def line(ok, text):
        nonlocal bad
        if ok is False:
            bad += 1
        print("[%s] %s" % ({True: " ok ", False: " !! ", None: "    "}[ok], text))

    why = guest_archive_server.refusal()
    line(why is None, why or "คีย์ ใบรับรอง และโฟลเดอร์พร้อม")
    line(None, "เก็บที่ %s — แขก %d คน" % (guest_archive.folder(), guest_archive.count()))
    unreadable = guest_archive._unreadable()
    if unreadable:
        line(None, "มี %d โฟลเดอร์ที่อ่าน record.json ไม่ได้ — ไม่ถูกลบเอง ให้คนดูก่อน" % unreadable)
    if consent.EVENT_GUEST in consent.ARCHIVE_VERSIONS:
        line(True, "ข้อความแจ้งที่ตู้ใช้ (%s) บอกแขกว่าเก็บสำเนาที่คอมของโครงการ" % consent.EVENT_GUEST)
    else:
        line(None, "ข้อความแจ้งที่ใช้อยู่ (%s) ยังไม่บอกแขกเรื่องคอมของโครงการ — ตู้จะยังไม่ส่งอะไรมา จนกว่าจะอนุมัติ %s"
             % (consent.EVENT_GUEST, ", ".join(sorted(consent.ARCHIVE_VERSIONS))))
    for ip in _addresses():
        line(None, "บรรทัดสำหรับ .env ของตู้: GUEST_ARCHIVE_URL=https://%s:%d" % (ip, port))
    print()
    print("พร้อม" if not bad else "ยังไม่พร้อม: แก้ %d ข้อที่มี [ !! ]" % bad)
    return 0 if not bad else 1


def show() -> int:
    rows = guest_archive.entries()
    for r in rows:
        print("%s  ลงทะเบียน %s  หมดอายุ %s  รูป %d  (%s)" % (r["name"], str(r["consent_at"])[:16],
                                                            str(r["expires_at"])[:10], r["pictures"], r["folder"]))
    print("%d คน — โฟลเดอร์ %s" % (len(rows), guest_archive.folder()))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="serve", choices=("serve", "check", "list", "purge", "revoke"))
    ap.add_argument("name", nargs="?", help="revoke: the name the guest registered (as `list` shows it)")
    ap.add_argument("--consent-at", help="revoke: only this consent (the list's time) when two guests share a name")
    ap.add_argument("--port", type=int, default=guest_archive_server.DEFAULT_PORT)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    if args.what == "check":
        return check(args.port)
    if args.what == "list":
        return show()
    if args.what == "revoke":
        if not args.name:
            print("ใส่ชื่อ: python scripts/guest_archive.py revoke \"<ชื่อ>\"")
            return 2
        at = None
        if args.consent_at:
            at = next((r["consent_at"] for r in guest_archive.entries()
                       if r["name"] == args.name and str(r["consent_at"]).startswith(args.consent_at)), None)
            if at is None:
                print("ไม่พบ %s ที่ลงทะเบียน %s" % (args.name, args.consent_at))
                return 1
        out = guest_archive.revoke(args.name, at)
        if not out["ok"]:
            print("ยังลบไม่ได้ (%s) — ปิดโปรแกรมที่เปิดรูปของแขกคนนี้อยู่ แล้วลองอีกครั้ง" % out["error"])
            return 1
        print("ลบแล้ว %d โฟลเดอร์ — ถ้ายังมีสำเนาค้างส่งจากตู้ คอมนี้จะปฏิเสธ (%d วัน) · ถอนที่ตู้/หุ่นด้วยถ้ายังไม่ได้ถอน"
              % (out["removed"], guest_archive.REVOKED_KEEP_DAYS))
        return 0
    if args.what == "purge":
        print("ลบที่หมดอายุแล้ว %d คน" % guest_archive.purge())
        return 0
    return asyncio.run(guest_archive_server.serve(args.host, args.port))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())
