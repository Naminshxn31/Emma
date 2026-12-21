"""Watch the robot's address on the venue Wi-Fi from this PC and say when it changes or the robot cannot be found.

Owner 26 Nov 2026 ~16:20 ("ก็ทำระบบถ้าเลขมันเปลี่ยนหรือถ้าไม่เจอให้แจ้งมาเลย"): the robot takes its address from the
router (DHCP, 192.168.79.7 that day); the staff phones open http://<robot>:8003/ceremony-control. A new address = every
phone's link is dead and the page only says "cannot reach the robot".

Every --every seconds: is the staff server's port (8003) open at the address we know? Two misses in a row = LOST, and
the robot is looked for, by its OWN marks only (never "the first thing with port 8003 open"):
  1. the ARP tables of this PC (every interface) for the robot's factory MAC;
  2. `adb mdns services` for its adb serial;
  3. a sweep of the venue subnet's port 8003, each open address confirmed by the MAC in ARP.
Each change is ONE stdout line (an event for whoever watches -- Claude's Monitor): OK / LOST / FOUND / BACK / NOT FOUND
(the last at most every --quiet seconds while it stays lost). Read-only: TCP connects, `arp -a`, `adb mdns services`.
Never a request to the robot's API, never a key.

    python scripts/robot_ip_watch.py [--ip 192.168.79.7] [--every 10]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import ipaddress
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAC = "3c-be-8e-6e-78-13"                      # the robot's factory MAC (memory: robot-zc3588a-state)
SERIAL = "fde47c416e2675d4"                    # its adb serial
PORT = 8003                                    # the staff pages (app/event_control_server.py)
ADB = ROOT / ".tmp" / "android-toolchain" / "sdk" / "platform-tools" / "adb.exe"
STATE_FILE = ROOT / ".tmp" / "robot_ip.txt"     # the last address found (gitignored .tmp)


def say(text: str) -> None:
    print("%s %s" % (time.strftime("%H:%M:%S"), text), flush=True)


def open_port(ip: str, port: int = PORT, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def _norm(mac: str) -> str:
    return mac.strip().lower().replace(":", "-")


def arp_ips() -> list[str]:
    """Every address this PC's ARP tables give the robot's MAC."""
    try:
        out = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=10,
                             encoding="utf-8", errors="replace").stdout
    except Exception:                                     # noqa: BLE001
        return []
    ips = []
    for line in out.splitlines():
        m = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F:-]{17})", line)
        if m and _norm(m.group(2)) == MAC:
            ips.append(m.group(1))
    return ips


def mdns_ips() -> list[str]:
    if not ADB.is_file():
        return []
    try:
        out = subprocess.run([str(ADB), "mdns", "services"], capture_output=True, text=True, timeout=15,
                             encoding="utf-8", errors="replace").stdout
    except Exception:                                     # noqa: BLE001
        return []
    return re.findall(r"adb-%s\S*\s+\S+\s+(\d+\.\d+\.\d+\.\d+):\d+" % SERIAL, out)


def sweep(subnet: str) -> list[str]:
    """Every address of `subnet` with the staff port open whose MAC (ARP, after the connect) is the robot's."""
    hosts = [str(h) for h in ipaddress.ip_network(subnet, strict=False).hosts()]
    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        opened = [ip for ip, ok in zip(hosts, pool.map(lambda h: open_port(h, PORT, 0.6), hosts)) if ok]
    mine = set(arp_ips())
    return [ip for ip in opened if ip in mine]


def find(subnet: str) -> tuple[str | None, str]:
    for how, ips in (("arp", arp_ips), ("mdns", mdns_ips)):
        for ip in ips():
            if open_port(ip):
                return ip, how
    for ip in sweep(subnet):
        return ip, "sweep"
    return None, ""


def robot_alive(ip: str) -> bool:
    """The robot itself answers at `ip` (its adb port, 5555) while its staff server does not: the server restarting
    (26 Nov 18:52: a deploy's restart read "NOT FOUND" for ~15 s), not the robot gone."""
    return open_port(ip, 5555, 1.5)


def remember(ip: str) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(ip, encoding="utf-8")
    except OSError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ip", help="the address to start from (default: the last one found, else 192.168.79.7)")
    ap.add_argument("--subnet", default="192.168.79.0/24")
    ap.add_argument("--every", type=float, default=10.0)
    ap.add_argument("--quiet", type=float, default=120.0, help="seconds between NOT FOUND lines while lost")
    ap.add_argument("--once", action="store_true", help="one check (and a search if it misses), then exit")
    args = ap.parse_args()
    known = args.ip or (STATE_FILE.read_text(encoding="utf-8").strip() if STATE_FILE.is_file() else "") or "192.168.79.7"
    misses, lost_since, said_missing, said_restart = 0, None, 0.0, False
    if open_port(known):
        say("ROBOT OK at %s -- link http://%s:%d/ceremony-control" % (known, known, PORT))
        remember(known)
    else:
        misses = 1
    while True:
        if args.once and misses == 0:
            return 0
        if misses:
            time.sleep(min(args.every, 3.0))
        else:
            time.sleep(args.every)
        if open_port(known):
            if lost_since is not None:
                say("ROBOT BACK at %s (same address, gone %.0f s)" % (known, time.time() - lost_since))
            misses, lost_since, said_restart = 0, None, False
            continue
        misses += 1
        if misses < 2:
            continue
        if lost_since is None:
            lost_since = time.time()
            say("ROBOT LOST at %s -- port %d not answering; looking for it" % (known, PORT))
        ip, how = find(args.subnet)
        if ip and ip != known:
            say("ROBOT FOUND at %s (was %s, by %s) -- NEW LINK http://%s:%d/ceremony-control" % (ip, known, how, ip, PORT))
            known, misses, lost_since = ip, 0, None
            remember(ip)
        elif ip == known:
            say("ROBOT BACK at %s" % known)
            misses, lost_since = 0, None
        elif robot_alive(known):
            if not said_restart:
                said_restart = True
                say("ROBOT UP at %s but its staff server (port %d) is not answering -- restarting? (same address)"
                    % (known, PORT))
        elif time.time() - said_missing >= args.quiet:
            said_missing = time.time()
            say("ROBOT NOT FOUND -- not at %s, not in ARP/mdns, not on %s port %d (off? other Wi-Fi? asleep?)"
                % (known, args.subnet, PORT))
        if args.once:
            return 0 if ip else 1


if __name__ == "__main__":
    sys.exit(main())
