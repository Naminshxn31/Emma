"""The hand in one room: a tiny local service that runs on that room's PC.

Emma's brain stays in one place. This is what a room lends her — actions
performed on the machine that is standing in that room, reachable over the LAN
by the server holding the conversation. No cloud, no account, no paid service:
the owner's rule for this piece was "ทำแบบ Local ไม่ก็ฟรี".

The shape is a CATALOGUE that is **entirely switched off** until a machine says
otherwise (owner, 2026-09-24: "อยากให้ควบคุมคอมได้ ส่วนที่ว่าจะให้ใช้อะไรบ้าง
ค่อยมาจำกัด"). Writing the abilities now and narrowing later is only safe in
that order: a capability nobody enabled cannot be called, so the list can grow
without the risk growing with it. `ROOM_AGENT_ALLOW` is that switch, and it is
empty by default — a freshly installed agent does nothing at all.

Four gates, and each one is a bug this repo has already paid for once:

**It fails closed.** No token configured means every command is refused, and
the boot line says so. `WS_TOKEN` shipped the other way round — `HOST=0.0.0.0`
next to `WS_TOKEN=""`, so the value that went out of the box was the one with
no door on it. A service that can drive a showroom PC does not repeat that.

**It listens on localhost until told otherwise.** The room PC and the server
are usually different machines, so this will normally be opened to the LAN —
but that is a decision someone makes on purpose, not a default that arrives by
forgetting.

**Programs come from the room's own list.** `open_program` resolves names
against the Start Menu, and that is not narrow enough here: measured on the
owner's machine, the Start Menu holds 120 entries and the word "cmd" matches
exactly one of them — "git cmd" — so the first run of these tests opened a
shell on his desktop. A list of what is installed is not a list of what a
stranger at a microphone may start. `ROOM_AGENT_PROGRAMS` is the room's list.

**Typing and clicking are a separate switch again.** Everything else here is a
named action with a fixed shape; `type_text` and `mouse_click` are general
computer control, where one misheard word becomes keystrokes on a real
machine. They need `ROOM_AGENT_INPUT=true` on top of being enabled, so nobody
turns them on by copying a line.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import hmac
import inspect
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("room_agent")

ROOT = Path(__file__).resolve().parent.parent

# Read this machine's .env BEFORE any of the settings below.
#
# Everywhere else in this repo the .env is read on the way through app.config,
# and that is enough because everything else imports app.config. This module
# deliberately does not: importing app.tools registers Emma's tools as a side
# effect, so the capabilities reach for it late. The result was a room agent
# that read its settings from an environment nothing had populated -- it came
# up on the default port, unnamed, tokenless and refusing everything, while a
# file two lines away said otherwise. The boot banner was honest about the
# state and silent about the cause, so it read as "configured wrong" rather
# than "the file was never opened". Caught 2026-09-25 by starting a built room
# package instead of exporting the variables by hand.
load_dotenv(ROOT / ".env")

#: Which room this machine is. Free text, but it is what the server's routing
#: table will match on, so it has to be the same string in both places.
ROOM_NAME = os.getenv("ROOM_AGENT_NAME", "").strip()
#: Shared secret, one per machine. Blank = refuse everything.
ROOM_TOKEN = os.getenv("ROOM_AGENT_TOKEN", "").strip()


def _list(var: str) -> set[str]:
    return {x.strip().lower() for x in os.getenv(var, "").split(",") if x.strip()}


#: Written on a list to mean "do not check this list". Owner, 2026-09-25:
#: "ทำได้ทั้งหมดก่อน ขอแค่เข้าไปควบคุมได้ก่อน" -- so it exists, but as a word
#: somebody typed on purpose, not as the value that arrives by forgetting.
#: Empty is still the default and the boot banner says out loud when a list is
#: open. It does NOT reach ROOM_AGENT_INPUT: keyboard and mouse stay their own
#: line, because the reason that switch is separate -- one misheard word
#: becomes keystrokes on a real machine -- is just as true in a room where
#: everything else is allowed.
OPEN_LIST = {"all", "*"}

#: Which capabilities this room turns on. Empty = none. `all` = the catalogue.
ALLOW: set[str] = _list("ROOM_AGENT_ALLOW")
#: What this room may open or close, by name, lower-case. `all` hands the
#: decision to the Start Menu, which is the wide setting the "git cmd" incident
#: in this file's header is about.
PROGRAMS: set[str] = _list("ROOM_AGENT_PROGRAMS")
#: The second switch for general keyboard/mouse control.
INPUT_ENABLED = os.getenv("ROOM_AGENT_INPUT", "").strip().lower() in {"1", "true", "yes", "on"}
HOST = os.getenv("ROOM_AGENT_HOST", "127.0.0.1").strip() or "127.0.0.1"
PORT = int(os.getenv("ROOM_AGENT_PORT", "8777"))

LOG_DIR = ROOT / "data" / "room-agent"
SHOT_DIR = LOG_DIR / "shots"

WINDOWS = sys.platform == "win32"


def _unsupported(what: str) -> dict:
    return {"ok": False, "error": "not supported on this machine",
            "detail": what,
            "instruction": "เครื่องนี้ทำสิ่งนี้ไม่ได้ ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}


# ==================== the machine-level actions ====================
# Delegated to app.tools.computer where it already exists (programs, browser,
# media keys); written here where it does not. Nothing is duplicated: a second
# copy of "start a program" would be a second copy of its allow-list too.

#: Keys a room may be asked to press. A fixed map, not free text — this is how
#: a presentation is driven without handing over the keyboard. The names are
#: what the server would say; the numbers are Windows virtual key codes.
KEYS: dict[str, int] = {
    "next_slide": 0x22,      # PageDown, what a presenter remote sends
    "previous_slide": 0x21,  # PageUp
    "start_slideshow": 0x74,  # F5
    "escape": 0x1B,
    "space": 0x20,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "home": 0x24, "end": 0x23,
}


def press_key(key: str) -> dict:
    name = (key or "").strip().lower()
    vk = KEYS.get(name)
    if vk is None:
        return {"ok": False, "error": "unknown key", "known": sorted(KEYS)}
    if not WINDOWS:
        return _unsupported("press_key")
    import ctypes

    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    # Fire and forget, like the media keys: which application answered is
    # unknowable from here, so the result never claims an outcome.
    return {"ok": True, "pressed": name,
            "note": "ส่งปุ่มแล้ว แต่ไม่รู้ว่าโปรแกรมไหนรับ ห้ามบอกว่าสไลด์เปลี่ยนแล้วถ้าไม่เห็นภาพยืนยัน"}


def list_windows() -> dict:
    """What is open on that screen — read-only, and the honest way to check.

    Emma cannot see the room's monitor. Without this the only way to report
    "the presentation is up" is to believe the command that was sent, which is
    exactly the mock-reported-as-ok mistake one machine over.
    """
    if not WINDOWS:
        return _unsupported("list_windows")
    import ctypes

    titles: list[str] = []
    user32 = ctypes.windll.user32
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def collect(handle, _param):
        if not user32.IsWindowVisible(handle):
            return True
        length = user32.GetWindowTextLengthW(handle)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, buf, length + 1)
            if buf.value.strip():
                titles.append(buf.value)
        return True

    user32.EnumWindows(proto(collect), None)
    return {"ok": True, "windows": titles[:40], "count": len(titles)}


def focus_window(title: str) -> dict:
    """Bring a window to the front by a piece of its title."""
    if not WINDOWS:
        return _unsupported("focus_window")
    import ctypes

    want = (title or "").strip().lower()
    listed = list_windows()
    matches = [t for t in listed.get("windows", []) if want in t.lower()]
    if not matches:
        return {"ok": False, "error": "no such window", "open": listed.get("windows", [])[:10]}
    if len(matches) > 1:
        # Same rule as open_program: ambiguity is a question, not a guess.
        return {"ok": False, "error": "ambiguous", "candidates": matches[:8]}
    user32 = ctypes.windll.user32
    handle = user32.FindWindowW(None, matches[0])
    if not handle:
        return {"ok": False, "error": "window disappeared"}
    user32.ShowWindow(handle, 9)          # SW_RESTORE
    user32.SetForegroundWindow(handle)
    return {"ok": True, "focused": matches[0]}


def screenshot() -> dict:
    """Save what the room screen shows, and return where it went — not the image.

    Read-only, and the only way Emma can verify anything she did here. The file
    stays on the room's own disk: a screen grab of a sales desk can hold a
    customer's name, so it is not sent anywhere by this call.
    """
    try:
        from PIL import ImageGrab
    except Exception:
        return _unsupported("screenshot (PIL not installed)")
    try:
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        image = ImageGrab.grab()
        path = SHOT_DIR / (datetime.now().strftime("%Y%m%d-%H%M%S") + ".png")
        image.save(path)
        return {"ok": True, "saved": str(path), "size": list(image.size)}
    except Exception:
        logger.exception("screenshot failed")
        return {"ok": False, "error": "screenshot failed"}


def screen() -> dict:
    """Return the current screen as a base64 JPEG, for the operator's console.

    Deliberately the opposite of `screenshot`: that one saves to disk and returns
    only a path, because a saved grab of a sales desk is a record nobody chose to
    keep. This one SENDS the image, so a person watching the control panel can see
    the room PC live. That is the owner looking at their own machine over the LAN,
    and the room token is the gate. Downscaled and JPEG so it is light enough to
    poll a few times a second; the real resolution is reported in `size`.
    """
    try:
        from PIL import ImageGrab
    except Exception:
        return _unsupported("screen (PIL not installed)")
    try:
        import base64
        import io as _io

        image = ImageGrab.grab()
        real = list(image.size)
        max_w = 1366
        if image.width > max_w:
            image = image.resize((max_w, round(image.height * max_w / image.width)))
        buf = _io.BytesIO()
        image.convert("RGB").save(buf, format="JPEG", quality=55)
        return {"ok": True, "jpeg_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
                "size": real}
    except Exception:
        logger.exception("screen grab failed")
        return {"ok": False, "error": "screen grab failed"}


def lock_screen() -> dict:
    if not WINDOWS:
        return _unsupported("lock_screen")
    import ctypes

    ok = bool(ctypes.windll.user32.LockWorkStation())
    return {"ok": ok} if ok else {"ok": False, "error": "lock failed"}


def monitor(state: str) -> dict:
    """Turn the room's display off or on."""
    if not WINDOWS:
        return _unsupported("monitor")
    import ctypes

    want = (state or "").strip().lower()
    if want not in {"off", "on"}:
        return {"ok": False, "error": "unknown state", "known": ["off", "on"]}
    HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER = 0xFFFF, 0x0112, 0xF170
    SMTO_ABORTIFHUNG = 0x0002
    lparam = 2 if want == "off" else -1
    # A plain SendMessageW broadcast is synchronous: it blocks until EVERY
    # top-level window answers, and one hung window froze the whole agent
    # (seen 2026-09-25 — the console click never returned). Time-box it and
    # abort on a hung window so a stuck app cannot take the agent down with it.
    #
    # The prototype is spelled out on purpose. Without argtypes/restype ctypes
    # marshals every argument as a 32-bit int on Win64: the out-buffer would be
    # written as an 8-byte DWORD_PTR into a 4-byte c_ulong (an out-of-bounds
    # write), and the "on" value -1 would be zero-extended instead of
    # sign-extended, so "wake the display" carried the wrong LPARAM while the
    # call still returned success.
    fn = ctypes.windll.user32.SendMessageTimeoutW
    fn.restype = ctypes.c_ssize_t                    # LRESULT
    fn.argtypes = [ctypes.c_void_p,                  # HWND
                   ctypes.c_uint,                    # UINT  message
                   ctypes.c_size_t,                  # WPARAM
                   ctypes.c_ssize_t,                 # LPARAM (signed: -1 sign-extends)
                   ctypes.c_uint,                    # fuFlags
                   ctypes.c_uint,                    # uTimeout (ms)
                   ctypes.POINTER(ctypes.c_size_t)]  # PDWORD_PTR (out)
    result = ctypes.c_size_t(0)
    sent = fn(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, lparam,
              SMTO_ABORTIFHUNG, 3000, ctypes.byref(result))
    if sent == 0:
        return {"ok": False, "error": "monitor command did not complete — a window was busy"}
    return {"ok": True, "monitor": want}


def type_text(text: str) -> dict:
    """General keyboard control. Behind ROOM_AGENT_INPUT for a reason."""
    if not WINDOWS:
        return _unsupported("type_text")
    import ctypes

    body = str(text or "")
    if not body:
        return {"ok": False, "error": "nothing to type"}
    if len(body) > 200:
        # A bound, because this arrives from speech: a transcript that runs
        # away should not become two thousand keystrokes.
        return {"ok": False, "error": "too long", "limit": 200}
    user32 = ctypes.windll.user32
    for ch in body:
        code = ord(ch)
        user32.keybd_event(0, code, 0x4, 0)      # KEYEVENTF_UNICODE
        user32.keybd_event(0, code, 0x4 | 0x2, 0)
    return {"ok": True, "typed_chars": len(body)}


def mouse_click(x: int, y: int) -> dict:
    """General pointer control. Behind ROOM_AGENT_INPUT for a reason."""
    if not WINDOWS:
        return _unsupported("mouse_click")
    import ctypes

    try:
        px, py = int(x), int(y)
    except (TypeError, ValueError):
        return {"ok": False, "error": "bad coordinates"}
    user32 = ctypes.windll.user32
    user32.SetCursorPos(px, py)
    user32.mouse_event(0x0002, 0, 0, 0, 0)       # left down
    user32.mouse_event(0x0004, 0, 0, 0, 0)       # left up
    return {"ok": True, "clicked": [px, py]}


def _computer(attr: str) -> Callable[..., Any]:
    """Late-bound call into app.tools.computer.

    Imported at call time, not module import: pulling that module in registers
    its functions as Emma's tools as a side effect, and this file is imported
    by tests that have nothing to do with the registry.
    """

    def call(**kwargs):
        try:
            from app.tools import computer
        except Exception as exc:                  # pragma: no cover - deployment shape
            # A room PC needs app/ AND two data files: app.tools.__init__ imports
            # app.config, which resolves paths through data/registry/source_registry.json
            # at import time and reaches data/projects/<id>/project.json from there.
            # Because THIS import is late, a machine missing them boots perfectly,
            # answers /health and runs list_windows, then fails the first time
            # somebody says "open the browser". Measured on a bare copy 2026-09-25.
            logger.error("delegated capability %s is unavailable: %s", attr, exc)
            return {"ok": False, "error": "this machine is not fully installed",
                    "detail": f"{attr}: {exc}",
                    "instruction": "เครื่องในห้องนี้ติดตั้งไม่ครบ ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}
        return getattr(computer, attr)(**kwargs)

    return call


@dataclass(frozen=True)
class Capability:
    run: Callable[..., Any]
    #: Argument names that must be present and non-empty.
    args: tuple[str, ...] = ()
    #: Argument names passed through when given.
    optional: tuple[str, ...] = ()
    #: read = looks only · act = does something named and reversible ·
    #: input = general keyboard/mouse, the second switch.
    risk: str = "act"
    #: Checked against the room's own program list before anything resolves.
    program_arg: str = ""
    what: str = ""


#: The whole surface. A name that is not here does not exist, and the server
#: cannot invent one. Everything is off until ROOM_AGENT_ALLOW names it.
#: The exit code the running agent uses to ask its supervisor (run_room_agent.py)
#: to relaunch it into freshly-applied code. Kept in step with the launcher.
UPDATE_EXIT_CODE = 97


def _code_version() -> str:
    """A short hash of the code this agent is running, so the console can tell a
    self-update actually took (health before != health after). Not a
    compatibility contract -- the capability list is that; this only answers
    'did the new code load'."""
    import hashlib

    h = hashlib.sha256()
    for rel in ("run_room_agent.py", "app/room_agent.py"):
        try:
            h.update((ROOT / rel).read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:12]


def _mac_hint() -> str:
    """This PC's primary MAC, so the console can fill rooms.json's "mac" for
    Wake-on-LAN WHILE the machine is still on -- you can't read it once it's off,
    which is exactly when WoL is used. uuid.getnode() returns the primary
    adapter; on a multi-NIC PC confirm it is the LAN one. Blank if it could only
    produce a random fallback (multicast bit set), so a guess never ships."""
    import uuid

    node = uuid.getnode()
    if (node >> 40) & 1:
        return ""
    return ":".join("%02X" % ((node >> (8 * i)) & 0xFF) for i in range(5, -1, -1))


def _verify_staged_agent(staging: Path) -> str:
    """Import the staged agent in a FRESH subprocess. Returns "" if it imports,
    else the error. This is the gate that makes self-update safe: broken code (a
    syntax error, or an import the room PC does not have) is caught BEFORE it
    replaces the running agent, not discovered after the swap when the agent is
    already down and nobody is at the machine."""
    import subprocess

    code = "import sys; sys.path.insert(0, r'%s'); import app.room_agent" % str(staging)
    try:
        out = subprocess.run([sys.executable, "-c", code], cwd=str(staging),
                             capture_output=True, timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:                          # pragma: no cover - env shape
        return f"could not run the check: {exc}"
    if out.returncode != 0:
        return (out.stderr or b"").decode("utf-8", "replace").strip()[-400:] or "import failed"
    return ""


def _swap_in(staging: Path, target: Path) -> None:
    """Replace the live app/ with the staged one, keeping the old code in
    app.prev so the supervisor can roll back if the new code will not boot.
    Same-volume renames, and on any error the old app/ is put straight back."""
    import shutil

    new_app, live_app, prev_app = staging / "app", target / "app", target / "app.prev"
    if new_app.is_dir():
        shutil.rmtree(prev_app, ignore_errors=True)
        moved = False
        if live_app.exists():
            os.replace(live_app, prev_app)            # keep the old code for rollback
            moved = True
        try:
            os.replace(new_app, live_app)
        except OSError:
            if moved:
                os.replace(prev_app, live_app)        # put the old code back
            raise
    # The launcher (run_room_agent.py) is only re-read at the next full restart;
    # copy it in but keep a .prev for manual recovery, and never gate on it.
    new_run = staging / "run_room_agent.py"
    if new_run.is_file():
        live_run = target / "run_room_agent.py"
        if live_run.is_file():
            shutil.copy2(live_run, target / "run_room_agent.py.prev")
        shutil.copy2(new_run, live_run)


def _apply_update_bundle(data: bytes, target: Path) -> dict:
    """Validate an agent-code bundle and swap it in atomically. Pure file work
    (no network, no restart) so it is unit-tested with a temp dir. Rejects
    anything that is not clearly an agent bundle, any path that escapes the tree,
    an over-large expansion, and -- the important one -- code that does not
    import."""
    import io
    import shutil
    import zipfile

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        return {"ok": False, "error": "update bundle is not a zip"}
    infos = zf.infolist()
    names = [i.filename for i in infos]
    if "run_room_agent.py" not in names or "app/room_agent.py" not in names:
        return {"ok": False, "error": "update bundle is not an agent (missing files)"}
    for name in names:
        p = name.replace("\\", "/")
        # No absolute path, no parent escape, and no drive letter / colon
        # (C:/…, C:evil) -- the bundle is code about to run, checked before a byte
        # is written even though extractall would also sanitise.
        if p.startswith("/") or ".." in p.split("/") or ":" in p:
            return {"ok": False, "error": "update bundle has unsafe paths"}
    # Zip-bomb guard: only the download was capped, not what it expands to.
    if sum(i.file_size for i in infos) > 200_000_000 or len(infos) > 5000:
        return {"ok": False, "error": "update bundle is too large when unpacked"}

    staging = target / ".update-staging"              # inside target: same-volume swap
    shutil.rmtree(staging, ignore_errors=True)
    try:
        zf.extractall(staging)
        broken = _verify_staged_agent(staging)
        if broken:
            return {"ok": False, "error": "update bundle does not run", "detail": broken,
                    "instruction": "โค้ดใหม่รันไม่ได้ ยกเลิกอัปเดต (ของเดิมยังอยู่) ห้ามบอกว่าอัปเดตแล้ว"}
        _swap_in(staging, target)
    except Exception as exc:                          # pragma: no cover - disk shape
        return {"ok": False, "error": "could not apply update", "detail": str(exc)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return {"ok": True}


def update(sha256: str = "") -> dict:
    """Pull the latest agent code from the management PC and restart into it.

    The source is FIXED in this machine's .env (ROOM_AGENT_UPDATE_URL): a caller
    with the room token can trigger an update but cannot point it at other code.
    `sha256`, when the console supplies it, is the hash that machine built the
    bundle to -- so a rogue host answering the office PC's IP over plain HTTP
    cannot substitute code. The bundle is verified (it must import) and staged
    before it replaces anything; the restart is the supervisor relaunching this
    process, which rolls back to app.prev if the new code will not boot."""
    import hashlib
    import threading
    import urllib.request

    url = os.getenv("ROOM_AGENT_UPDATE_URL", "").strip()
    if not url:
        return {"ok": False, "error": "no update source configured on this machine",
                "instruction": "เครื่องนี้ยังไม่ได้ตั้ง ROOM_AGENT_UPDATE_URL"}
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            data = response.read(50_000_001)          # 50 MB cap (+1 to notice overflow)
    except Exception as exc:
        return {"ok": False, "error": "could not fetch the update", "detail": str(exc)}
    if len(data) > 50_000_000:
        return {"ok": False, "error": "update bundle is too large"}
    want = (sha256 or "").strip().lower()
    if want:
        got = hashlib.sha256(data).hexdigest()
        if got != want:
            return {"ok": False, "error": "update bundle failed the integrity check",
                    "detail": "expected %s…, got %s…" % (want[:12], got[:12]),
                    "instruction": "ไฟล์อัปเดตไม่ตรงกับที่เครื่องคุมสร้าง ยกเลิกแล้ว ห้ามบอกว่าอัปเดตแล้ว"}
    applied = _apply_update_bundle(data, ROOT)
    if not applied.get("ok"):
        return applied
    # The reply has to reach the console before the process exits. A daemon
    # thread gives it a moment, then exits with the code the supervisor
    # relaunches on. If the new code does not boot, the supervisor restores
    # app.prev -- so a bad update self-heals instead of stranding the agent.
    def _restart() -> None:
        time.sleep(1.0)
        os._exit(UPDATE_EXIT_CODE)

    threading.Thread(target=_restart, daemon=True).start()
    return {"ok": True, "updated": True,
            "instruction": "อัปเดตโค้ดแล้ว กำลังรีสตาร์ต agent (~2 วิ) — เช็ก health อีกที "
                           "ถ้าโค้ดใหม่มีปัญหา ตัวคุมจะถอยกลับให้เอง"}


def reboot() -> dict:
    """Restart this PC. It comes back on its own -- no Wake-on-LAN needed, which
    is why this is the safe one to use on a stuck machine from the console."""
    if not WINDOWS:
        return _unsupported("reboot")
    import subprocess

    r = subprocess.run(["shutdown", "/r", "/t", "3"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:                             # e.g. the privilege is missing
        return {"ok": False, "error": "restart command was refused",
                "detail": (r.stderr or b"").decode("utf-8", "replace").strip()[:200],
                "instruction": "สั่งรีสตาร์ทเครื่องไม่สำเร็จ ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}
    return {"ok": True, "power": "restart",
            "instruction": "สั่งรีสตาร์ทแล้ว เครื่องจะปิดแล้วเปิดกลับมาเอง"}


def shutdown() -> dict:
    """Shut this PC down. It will NOT power back on from here -- that needs
    Wake-on-LAN or someone at the machine. Say so; do not imply otherwise."""
    if not WINDOWS:
        return _unsupported("shutdown")
    import subprocess

    r = subprocess.run(["shutdown", "/s", "/t", "3"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        return {"ok": False, "error": "shutdown command was refused",
                "detail": (r.stderr or b"").decode("utf-8", "replace").strip()[:200],
                "instruction": "สั่งปิดเครื่องไม่สำเร็จ ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}
    return {"ok": True, "power": "shutdown",
            "instruction": "สั่งปิดเครื่องแล้ว เปิดกลับจากที่นี่ไม่ได้ (ต้อง Wake-on-LAN หรือกดเปิดที่เครื่อง)"}


# ==================== Emma's face on this room's screen ====================
# Owner 28 Oct 2026: "จอห้องนั้นต้องเปิดเว็บทิ้งไว้หรอ ไม่เอาๆ เอาแบบหุ่นไปอยู่ใกล้
# จอห้องนั้น หรือสั่งให้เปิดจอก็ให้หุ่นเชื่อมจอเลย". The screen keeps nothing open:
# the robot's server asks for its own face page here when it comes near (or a
# guest asks) and takes it down again (app/room_screens.py on the robot).
#
# A kiosk window of the browser already on the PC, in a profile of its OWN:
# with the everyday profile Chrome hands the URL to the browser that is
# already running and exits -- --kiosk is ignored and a tab opens in the
# middle of somebody's work. The window is found again by that profile path
# in its command line, never by a remembered pid: the agent can restart
# between open and close, and a pid can be reused by anything.

EMMA_SCREEN_PROFILE = LOG_DIR / "emma-screen"
_EMMA_BROWSERS = (
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
)
#: Autoplay because nobody is at the keyboard to tap it (the page is muted
#: unless its URL asks for sound -- the robot speaks in the same room, and
#: its microphone would hear itself from this speaker). The crash-bubble pair:
#: a window closed by force otherwise asks "restore pages?" on the next open.
_EMMA_FLAGS = ("--kiosk", "--no-first-run", "--no-default-browser-check",
               "--autoplay-policy=no-user-gesture-required",
               "--hide-crash-restore-bubble", "--disable-session-crashed-bubble",
               "--noerrdialogs", "--disable-features=Translate",
               "--overscroll-history-navigation=0", "--disable-pinch",
               # Less of Chrome's own traffic. Not none: measured 28 Oct, the
               # kiosk still opened connections to Google with these and eight
               # more "quiet" flags -- Chrome's own services, nothing from the
               # page (it loads only from the robot).
               "--disable-background-networking", "--disable-component-update")


def _emma_browser() -> str:
    """Chrome, else Edge (every Windows 10/11 has Edge). ROOM_AGENT_BROWSER
    names one explicitly."""
    chosen = os.getenv("ROOM_AGENT_BROWSER", "").strip()
    for raw in ((chosen,) if chosen else _EMMA_BROWSERS):
        path = os.path.expandvars(raw)
        if path and "%" not in path and Path(path).is_file():
            return path
    return ""


def _emma_page(url: str) -> bool:
    """Only the robot's face page: http(s), a host, the path /mirror, no
    credentials, no fragment. This is not open_in_browser with a kiosk flag
    -- a full-screen window nobody can close from the keyboard is the wrong
    shape for "any web page"."""
    from urllib.parse import urlparse

    try:
        p = urlparse((url or "").strip())
        p.port                                   # raises on a malformed port
    except ValueError:
        return False
    return (p.scheme in ("http", "https") and bool(p.hostname) and p.path == "/mirror"
            and p.username is None and p.password is None and not p.fragment)


def _emma_windows(close: bool, profile: Path | None = None) -> int:
    """How many browser processes run in the Emma profile (or `profile`: the globe's own); with close=True
    they are closed -- politely first (a clean exit leaves no restore bubble),
    by force after 3 s. -EncodedCommand: no quoting of the profile path."""
    import base64
    import subprocess

    profile = str(profile or EMMA_SCREEN_PROFILE).replace("'", "''")
    script = (
        "$d = '%s'; "
        "$p = @(Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
        "Where-Object { $_.CommandLine -and $_.CommandLine.Contains($d) }); "
        "if (%s) { "
        "foreach ($x in $p) { if ($x.CommandLine -notlike '*--type=*') { "
        "try { (Get-Process -Id $x.ProcessId -ErrorAction Stop).CloseMainWindow() | Out-Null } catch {} } }; "
        "for ($i = 0; $i -lt 30; $i++) { "
        "if (-not @($p | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }).Count) { break }; "
        "Start-Sleep -Milliseconds 100 }; "
        "foreach ($x in $p) { Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue } }; "
        "$p.Count" % (profile, "$true" if close else "$false"))
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
         base64.b64encode(script.encode("utf-16-le")).decode("ascii")],
        capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return int((out.stdout or b"").decode("ascii", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0


def _prepare_profile(where: Path | None = None) -> None:
    """The profile's own settings, written before every open (a fresh profile
    reads a seeded file): the record of a clean last exit -- what Chrome
    reads to offer "restore pages?" -- and translation off. The first open on
    a real desktop (28 Oct) put Google Translate's bubble over the kiosk:
    the PC's Chrome is English and Emma's page is Thai."""
    prefs = (where or EMMA_SCREEN_PROFILE) / "Default" / "Preferences"
    try:
        data = json.loads(prefs.read_text(encoding="utf-8")) if prefs.is_file() else {}
        if not isinstance(data, dict):
            data = {}
        profile = data.setdefault("profile", {})
        profile["exit_type"] = "Normal"
        profile["exited_cleanly"] = True
        data.setdefault("translate", {})["enabled"] = False
        prefs.parent.mkdir(parents=True, exist_ok=True)
        prefs.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        logger.warning("could not prepare the Emma screen profile")


#: The display stays awake while Emma is on it: a 3D page is not video, so
#: Chrome holds no wake lock, and a sales-room PC that blanks after ten idle
#: minutes would put her face out mid-conversation. Execution state belongs to
#: a thread, so one thread holds it until the window is closed.
_awake = {"stop": None}


def _keep_display_on(on: bool) -> None:
    import threading

    stop = _awake["stop"]
    if stop is not None:
        stop.set()
        _awake["stop"] = None
    if not on or not WINDOWS:
        return
    import ctypes

    event = threading.Event()

    def hold() -> None:
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        event.wait()
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)

    _awake["stop"] = event
    threading.Thread(target=hold, name="emma-screen-awake", daemon=True).start()


def displays() -> list[dict]:
    """This PC's monitors (owner 28 Oct: "มันจะมี 2 จอ ให้ขึ้นจอใหญ่ได้ไหม" -- the
    multimedia room's PC drives a ~22" MSI monitor and a second screen that
    reports no size). Device name, primary, the rectangle in physical pixels,
    and the size the screen itself reports (EDID, mm; 0 = it does not say).
    `hmon` is kept for the agent only; /health shows the rest."""
    if not WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    found: list[dict] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def each(hmon, _hdc, _rect, _lp):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            mm = (0, 0)
            dc = gdi32.CreateDCW("DISPLAY", info.szDevice, None, None)
            if dc:
                mm = (gdi32.GetDeviceCaps(dc, 4), gdi32.GetDeviceCaps(dc, 6))   # HORZSIZE, VERTSIZE
                gdi32.DeleteDC(dc)
            found.append({"device": info.szDevice.replace("\\\\.\\", ""), "primary": bool(info.dwFlags & 1),
                          "x": r.left, "y": r.top, "width": r.right - r.left, "height": r.bottom - r.top,
                          "mm": list(mm), "hmon": hmon})
        return True

    # Physical pixels on every monitor, whatever this process's DPI setting:
    # a scaled screen otherwise reports a virtual rectangle (2048 wide at -1920).
    old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        user32.EnumDisplayMonitors(None, None, proc(each), 0)
    finally:
        if old:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
    return found


def _safe_displays() -> list[dict]:
    try:
        return displays()
    except Exception:                    # a health check must answer whatever the GPU says
        logger.exception("could not list the displays")
        return []


def _pick_display(which: str) -> dict | None:
    """'' / primary = the primary; secondary = the other one of two;
    DISPLAYn (or n) = that one. None = no such screen (the open says so)."""
    found = displays()
    want = (which or "").strip().upper().replace("\\\\.\\", "")
    if not found:
        return None
    if want in ("", "PRIMARY"):
        return next((d for d in found if d["primary"]), found[0])
    if want == "SECONDARY":
        others = [d for d in found if not d["primary"]]
        return others[0] if len(others) == 1 else None
    if want.isdigit():
        want = "DISPLAY" + want
    return next((d for d in found if d["device"].upper() == want), None)


def _bring_to_front(pid: int, wait_s: float = 12.0, display: dict | None = None, title: str | None = None) -> bool:
    """The kiosk window over whatever the room PC is showing.

    The agent is a background process (a logon task), and Windows does not let
    a background process put a NEW window in front of the one in use: on the
    multimedia room's PC (28 Oct) Emma came up behind an open PowerShell
    window -- behind a presentation she would never be seen. Topmost needs no
    foreground right, so the window goes topmost (until it is closed); focus
    is asked for but not forced -- no synthetic key press on somebody's PC.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    found: list = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) <= 0:
            return True
        if title is not None:
            # by the page's title, whatever process owns the window (the globe, 26 Nov: Edge's window was not the
            # launched pid's -- never found, never topmost, left behind)
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value.startswith(title):
                found.append(hwnd)
        elif owner.value == pid:
            found.append(hwnd)
        return True

    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        found.clear()
        user32.EnumWindows(each, 0)
        if found:
            HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_SHOWWINDOW = -1, 0x1, 0x2, 0x40
            hwnd = found[0]
            if display is not None and user32.MonitorFromWindow(hwnd, 2) != display["hmon"]:
                # Chrome reads --window-position in its own units; when the
                # window still lands on the other screen, move it there whole
                # (physical pixels, so this thread speaks them too).
                old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
                try:
                    user32.SetWindowPos(hwnd, HWND_TOPMOST, display["x"], display["y"], display["width"],
                                        display["height"], SWP_SHOWWINDOW)
                finally:
                    if old:
                        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
            else:
                user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW)
            user32.SetForegroundWindow(hwnd)
            _hide_pointer(hwnd)
            return True
        time.sleep(0.25)
    logger.warning("the Emma screen window did not appear within %.0fs", wait_s)
    return False


#: After the window is up: long enough for the page and its `cursor: none` to be in.
POINTER_PARK_AFTER_S = 4.0
#: ... and again this much later, twice (~12 s, ~30 s), while the pointer is still on the window: at 4 s the page may not
#: have painted yet (slow Wi-Fi to the robot) and the move then lands on Chrome's blank page (review 25 Nov).
POINTER_PARK_AGAIN_S = (8.0, 18.0)


def _hide_pointer(hwnd, after_s: float = POINTER_PARK_AFTER_S, again: tuple = POINTER_PARK_AGAIN_S) -> bool:
    """The hall's screen shows no mouse pointer (owner 25 Nov: "จอด้านข้างตอนเปิดตัวยังมีเมาท์"). The page says
    `cursor: none`, but Windows only asks a window for its cursor when the mouse moves -- a kiosk window opened under a
    pointer nobody touches keeps the arrow for ever. Only when the pointer is ON this window (somebody working on another
    screen of the PC keeps theirs): it goes to the window's bottom-right corner in two steps, each a mouse move over the
    page, so Chrome applies the page's cursor. No click, no key. True = moved (at least once)."""
    moved = False
    for wait in (after_s, *again):
        time.sleep(max(0.0, wait))
        moved = _park_pointer(hwnd) or moved
    return moved


def _park_pointer(hwnd) -> bool:
    """One parking of `_hide_pointer`, in physical pixels (per-monitor v2, as `_bring_to_front` places the window): an
    agent that is DPI-unaware reads a scaled rect and a scaled pointer on a mixed-DPI notebook (review 25 Nov)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    set_ctx = getattr(user32, "SetThreadDpiAwarenessContext", None)
    old = set_ctx(ctypes.c_void_p(-4)) if set_ctx else None
    try:
        rect, here = wintypes.RECT(), wintypes.POINT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)) or not user32.GetCursorPos(ctypes.byref(here)):
            return False
        if not (rect.left <= here.x < rect.right and rect.top <= here.y < rect.bottom):
            return False
        user32.SetCursorPos(rect.right - 3, rect.bottom - 3)
        time.sleep(0.05)
        user32.SetCursorPos(rect.right - 2, rect.bottom - 2)
        return True
    finally:
        if set_ctx and old:
            set_ctx(ctypes.c_void_p(old))


# ---- while Emma is on the screen, the screen and the sound are hers ----------------------------------------------
# Owner 28 Nov 2026 (the hall laptop .250 drives the big screen): "เวลาที่เปิดวิดีโอ หรือเปิดเพลง เราสามารถปิดหรือหยุดทุกอย่าง
# แล้วเราใช้ทั้งจอและเสียงเลยได้ไหม" -> "ทำเลย". From emma_screen_open to emma_screen_close one PowerShell process (the
# "keeper") holds the room: the master volume unmuted (and set to ROOM_AGENT_SCREEN_VOLUME when given), every other
# program's audio session muted -- also one that starts playing later (it looks every 1.5 s) --, the other windows
# minimized, Windows' toast notifications off. On close it puts back exactly what it changed: the sessions it muted, the
# volume and mute it found, the windows it minimized (not activated), the notifications setting. Windows are minimized,
# never closed: somebody's unsaved work is on that laptop. A child process, not ctypes COM in the agent: a wrong vtable
# slot in Core Audio is an access violation that would take the agent down with it. The keeper stops by itself when the
# agent's process is gone, and a later keeper first puts back a state file one left behind (the notifications setting
# is in the registry: a keeper killed mid-show must not leave toasts off for good).

#: ROOM_AGENT_OWN_ROOM=off = the screen opens as before (nothing muted or minimized).
OWN_ROOM = os.getenv("ROOM_AGENT_OWN_ROOM", "on").strip().lower() not in ("0", "off", "false", "no")
_own = {"proc": None, "token": "", "stopped": False, "players_closed": [], "players_thread": None}

_OWN_CS = r"""
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

namespace EmmaRoom {
  [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorCo {}
  [Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IMMDeviceEnumerator {
    int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint);
  }
  [Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IMMDevice {
    int Activate(ref Guid iid, int clsCtx, IntPtr activationParams, [MarshalAs(UnmanagedType.IUnknown)] out object iface);
  }
  [Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioEndpointVolume {
    int RegisterControlChangeNotify(IntPtr p);
    int UnregisterControlChangeNotify(IntPtr p);
    int GetChannelCount(out uint n);
    int SetMasterVolumeLevel(float level, ref Guid ctx);
    int SetMasterVolumeLevelScalar(float level, ref Guid ctx);
    int GetMasterVolumeLevel(out float level);
    int GetMasterVolumeLevelScalar(out float level);
    int SetChannelVolumeLevel(uint ch, float level, ref Guid ctx);
    int SetChannelVolumeLevelScalar(uint ch, float level, ref Guid ctx);
    int GetChannelVolumeLevel(uint ch, out float level);
    int GetChannelVolumeLevelScalar(uint ch, out float level);
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, ref Guid ctx);
    int GetMute([MarshalAs(UnmanagedType.Bool)] out bool mute);
  }
  [Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionManager2 {
    int GetAudioSessionControl(IntPtr a, int b, out IntPtr c);
    int GetSimpleAudioVolume(IntPtr a, int b, out IntPtr c);
    int GetSessionEnumerator(out IAudioSessionEnumerator e);
  }
  [Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionEnumerator {
    int GetCount(out int n);
    int GetSession(int i, out IAudioSessionControl2 s);
  }
  [Guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAudioSessionControl2 {
    int GetState(out int state);
    int GetDisplayName(out IntPtr name);
    int SetDisplayName(IntPtr v, ref Guid ctx);
    int GetIconPath(out IntPtr path);
    int SetIconPath(IntPtr v, ref Guid ctx);
    int GetGroupingParam(out Guid g);
    int SetGroupingParam(ref Guid g, ref Guid ctx);
    int RegisterAudioSessionNotification(IntPtr n);
    int UnregisterAudioSessionNotification(IntPtr n);
    int GetSessionIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string id);
    int GetSessionInstanceIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string id);
    int GetProcessId(out uint pid);
    int IsSystemSoundsSession();
    int SetDuckingPreference([MarshalAs(UnmanagedType.Bool)] bool optOut);
  }
  [Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface ISimpleAudioVolume {
    int SetMasterVolume(float level, ref Guid ctx);
    int GetMasterVolume(out float level);
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, ref Guid ctx);
    int GetMute([MarshalAs(UnmanagedType.Bool)] out bool mute);
  }

  public class Session { public uint Pid; public string Id; public bool Muted; }

  public static class Audio {
    static Guid none = Guid.Empty;
    static IMMDevice Device() {
      var e = (IMMDeviceEnumerator)(new MMDeviceEnumeratorCo());
      IMMDevice d;
      Marshal.ThrowExceptionForHR(e.GetDefaultAudioEndpoint(0, 0, out d));   // eRender, eConsole
      return d;
    }
    static object Activate(Guid iid) {
      object o;
      Marshal.ThrowExceptionForHR(Device().Activate(ref iid, 23, IntPtr.Zero, out o));   // CLSCTX_ALL
      return o;
    }
    static IAudioEndpointVolume Endpoint() { return (IAudioEndpointVolume)Activate(typeof(IAudioEndpointVolume).GUID); }
    public static float GetVolume() { float v; Marshal.ThrowExceptionForHR(Endpoint().GetMasterVolumeLevelScalar(out v)); return v; }
    public static bool GetMute() { bool m; Marshal.ThrowExceptionForHR(Endpoint().GetMute(out m)); return m; }
    public static void SetVolume(float v) { Marshal.ThrowExceptionForHR(Endpoint().SetMasterVolumeLevelScalar(v, ref none)); }
    public static void SetMute(bool m) { Marshal.ThrowExceptionForHR(Endpoint().SetMute(m, ref none)); }
    static IEnumerable<IAudioSessionControl2> Each() {
      var mgr = (IAudioSessionManager2)Activate(typeof(IAudioSessionManager2).GUID);
      IAudioSessionEnumerator en;
      Marshal.ThrowExceptionForHR(mgr.GetSessionEnumerator(out en));
      int n;
      Marshal.ThrowExceptionForHR(en.GetCount(out n));
      for (int i = 0; i < n; i++) {
        IAudioSessionControl2 s;
        if (en.GetSession(i, out s) == 0 && s != null) yield return s;
      }
    }
    public static List<Session> Sessions() {
      var list = new List<Session>();
      foreach (var s in Each()) {
        try {
          uint pid; s.GetProcessId(out pid);
          string id; s.GetSessionInstanceIdentifier(out id);
          bool m; ((ISimpleAudioVolume)s).GetMute(out m);
          list.Add(new Session { Pid = pid, Id = id, Muted = m });
        } catch { }
      }
      return list;
    }
    public static bool SetSessionMute(string id, bool mute) {
      foreach (var s in Each()) {
        try {
          string sid; s.GetSessionInstanceIdentifier(out sid);
          if (sid == id) return ((ISimpleAudioVolume)s).SetMute(mute, ref none) == 0;
        } catch { }
      }
      return false;
    }
  }

  public static class Win {
    delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern int GetWindowTextLength(IntPtr h);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr h, int cmd);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int i);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, uint cmd);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h, int attr, out int v, int size);
    static readonly string[] Shell = { "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW" };

    public static List<long> Others(HashSet<uint> keep, HashSet<uint> only) {
      var found = new List<long>();
      EnumWindows((h, l) => {
        if (!IsWindowVisible(h) || IsIconic(h) || GetWindowTextLength(h) == 0) return true;
        if (GetWindow(h, 4) != IntPtr.Zero) return true;                       // GW_OWNER: a dialog of another window
        if ((GetWindowLong(h, -20) & 0x80) != 0) return true;                  // WS_EX_TOOLWINDOW
        int cloaked;
        if (DwmGetWindowAttribute(h, 14, out cloaked, 4) == 0 && cloaked != 0) return true;   // DWMWA_CLOAKED
        var cls = new StringBuilder(64);
        GetClassName(h, cls, 64);
        if (Array.IndexOf(Shell, cls.ToString()) >= 0) return true;
        uint pid;
        GetWindowThreadProcessId(h, out pid);
        if (keep.Contains(pid) || (only != null && !only.Contains(pid))) return true;
        found.Add(h.ToInt64());
        return true;
      }, IntPtr.Zero);
      return found;
    }
    public static List<long> Minimize(HashSet<uint> keep, HashSet<uint> only) {
      var done = Others(keep, only);
      foreach (var h in done) ShowWindowAsync(new IntPtr(h), 6);              // SW_MINIMIZE
      return done;
    }
    public static void Restore(long[] hs) {
      foreach (var x in hs) {
        var h = new IntPtr(x);
        if (IsWindow(h) && IsIconic(h)) ShowWindowAsync(h, 4);                // SW_SHOWNOACTIVATE
      }
    }
  }
}
"""

_OWN_PS = r"""
$ErrorActionPreference = 'Stop'
$keepDirs = @(__KEEP__)
$volume = __VOLUME__
$volumeDelta = __DELTA__
$agentPid = __AGENT__
$stopFile = '__STOP__'
$stateFile = '__STATE__'
$logFile = '__LOG__'
$mode = '__MODE__'
$only = __ONLY__
$lingerS = __LINGER__
$toastKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\PushNotifications'
$browsers = @('chrome', 'msedge')
Add-Type -TypeDefinition @'
__CS__
'@

function Log($m) { try { Add-Content -LiteralPath $logFile -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding UTF8 } catch {} }

# Emma's (and the globe's) browser: its processes by the profile path in their command line, and their children.
# Throws when the process list cannot be read -- a pass that cannot tell hers from the rest mutes nothing.
function Keep-Pids {
  $set = New-Object 'System.Collections.Generic.HashSet[uint32]'
  $procs = @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'")
  foreach ($p in $procs) {
    if ($p.CommandLine) { foreach ($d in $keepDirs) { if ($p.CommandLine.Contains($d)) { [void]$set.Add([uint32]$p.ProcessId) } } }
  }
  for ($round = 0; $round -lt 3; $round++) {
    foreach ($p in $procs) { if ($set.Contains([uint32]$p.ParentProcessId)) { [void]$set.Add([uint32]$p.ProcessId) } }
  }
  return ,$set
}

function Exe-Of($p) {
  if ([uint32]$p -eq 0) { return '' }
  try { $x = (Get-Process -Id ([int]$p) -ErrorAction Stop).Path; if ($x) { return $x.ToLowerInvariant() } } catch {}
  return ''
}

function In-Scope($p) { return ($null -eq $only) -or $only.Contains([uint32]$p) }

function Save-State($s) { try { ($s | ConvertTo-Json -Depth 4) | Set-Content -LiteralPath $stateFile -Encoding UTF8 } catch { Log ('state not saved: ' + $_) } }

function Put-Back($s) {
  # Windows keeps a program's mute for its next sounds: a session of a program this keeper muted that came up muted is
  # this keeper's to unmute too
  $paths = @(@($s.paths) | Where-Object { $_ })
  $before = @($s.premuted)
  try {
    foreach ($x in [EmmaRoom.Audio]::Sessions()) {
      if (-not $x.Muted -or ($before -contains $x.Id)) { continue }
      if ((@($s.muted) -contains $x.Id) -or ($paths.Count -and ($paths -contains (Exe-Of $x.Pid)))) {
        try { [void][EmmaRoom.Audio]::SetSessionMute($x.Id, $false) } catch {}
      }
    }
  } catch { Log ('sounds not put back: ' + $_) }
  try { if ($s.vol_set) { [EmmaRoom.Audio]::SetVolume([float]$s.master_vol) }; [EmmaRoom.Audio]::SetMute([bool]$s.master_mute) } catch { Log ('volume not put back: ' + $_) }
  try {
    if ($s.toast_had) { Set-ItemProperty -Path $toastKey -Name ToastEnabled -Value ([int]$s.toast_old) -Type DWord }
    else { Remove-ItemProperty -Path $toastKey -Name ToastEnabled -ErrorAction SilentlyContinue }
  } catch { Log ('notifications not put back: ' + $_) }
  try { [EmmaRoom.Win]::Restore([long[]]@($s.minimized)) } catch {}
}

# Windows writes a program's mute down when its sound ENDS (measured 28 Nov: a program muted here that quit mid-show
# came up muted after the close, though another of its sessions had been unmuted since): a session of a program muted
# here that comes up muted after the close -- one not there at the close -- is unmuted, for $lingerS. One already there
# (or first seen unmuted and muted later by somebody) is left alone. Ends early when a new keeper holds the room.
function Linger($s) {
  $paths = @(@($s.paths) | Where-Object { $_ })
  if (-not $paths.Count) { return }
  $seen = @{}
  foreach ($x in [EmmaRoom.Audio]::Sessions()) { $seen[$x.Id] = $true }
  Log ('watching ' + $paths.Count + ' muted program(s) for ' + $lingerS + ' s')
  $until = (Get-Date).AddSeconds($lingerS)
  while ((Get-Date) -lt $until) {
    if (Test-Path -LiteralPath $stateFile) { Log 'a new keeper holds the room'; return }
    try {
      foreach ($x in [EmmaRoom.Audio]::Sessions()) {
        if ($seen.ContainsKey($x.Id)) { continue }
        $seen[$x.Id] = $true
        if ($x.Muted -and ($paths -contains (Exe-Of $x.Pid)) -and -not (Test-Path -LiteralPath $stateFile)) {
          if ([EmmaRoom.Audio]::SetSessionMute($x.Id, $false)) { Log 'unmuted a program that came back muted' }
        }
      }
    } catch {}
    Start-Sleep -Seconds 2
  }
}

# A state file nobody put back (a keeper killed, the PC down mid-show). Unreadable: notifications back on -- the one
# setting that outlives a reboot.
# Its programs come back: a reboot mid-show ended every muted session muted, and Windows keeps that.
function Restore-Left {
  if (-not (Test-Path -LiteralPath $stateFile)) { return @() }
  $paths = @()
  try {
    $old = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    $paths = @(@($old.paths) | Where-Object { $_ })
    Put-Back $old
    Log 'put back a state left behind'
  } catch { Remove-ItemProperty -Path $toastKey -Name ToastEnabled -ErrorAction SilentlyContinue; Log 'a state left behind was unreadable: notifications on' }
  Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
  return ,$paths
}

if ($mode -eq 'volume') {
  # the cards page's "เสียงจอใหญ่ − / +" (owner 1 Dec ~07:50: every sound of the hall at once = this laptop's master volume):
  # `$volume` 0-100 = set it, else `$volumeDelta` points up / down, else read. A change unmutes (a muted laptop is silent at
  # any level). Nothing of the keeper: its state file, sessions and windows are untouched.
  $v = [double][EmmaRoom.Audio]::GetVolume() * 100.0
  if ($volume -ge 0) { $v = [double]$volume } elseif ($volumeDelta -ne 0) { $v = [Math]::Round($v) + $volumeDelta }
  if (($volume -ge 0) -or ($volumeDelta -ne 0)) {
    $v = [Math]::Max(0.0, [Math]::Min(100.0, $v))
    [EmmaRoom.Audio]::SetMute($false)
    [EmmaRoom.Audio]::SetVolume([float]($v / 100.0))
  }
  @{ ok = $true; master_volume = [EmmaRoom.Audio]::GetVolume(); master_mute = [EmmaRoom.Audio]::GetMute() } | ConvertTo-Json -Compress
  exit 0
}
if ($mode -eq 'check') {
  $keep = Keep-Pids
  $sessions = @([EmmaRoom.Audio]::Sessions() | ForEach-Object { @{ pid = $_.Pid; muted = $_.Muted; kept = $keep.Contains($_.Pid) } })
  @{ ok = $true; master_volume = [EmmaRoom.Audio]::GetVolume(); master_mute = [EmmaRoom.Audio]::GetMute();
     sessions = $sessions; windows_to_minimize = @([EmmaRoom.Win]::Others($keep, $only)).Count; kept_pids = $keep.Count } | ConvertTo-Json -Depth 4 -Compress
  exit 0
}
if ($mode -eq 'putback') { $left = Restore-Left; Linger ([ordered]@{ paths = @($left) }); exit 0 }

# hold. A keeper before this one puts its state back on its way out -- wait for it; one nobody is putting back is put
# back here first.
for ($i = 0; ($i -lt 40) -and (Test-Path -LiteralPath $stateFile); $i++) { Start-Sleep -Milliseconds 150 }
$inherited = Restore-Left

$toast = Get-ItemProperty -Path $toastKey -Name ToastEnabled -ErrorAction SilentlyContinue
$state = [ordered]@{
  toast_had = [bool]($null -ne $toast); toast_old = $(if ($toast) { [int]$toast.ToastEnabled } else { 1 })
  master_mute = [EmmaRoom.Audio]::GetMute(); master_vol = [EmmaRoom.Audio]::GetVolume(); vol_set = ($volume -ge 0)
  muted = @(); paths = @(@($inherited) | Where-Object { $_ }); minimized = @()
  premuted = @(@([EmmaRoom.Audio]::Sessions()) | Where-Object { $_.Muted } | ForEach-Object { $_.Id })
}
Save-State $state
try { [EmmaRoom.Audio]::SetMute($false); if ($volume -ge 0) { [EmmaRoom.Audio]::SetVolume([float]($volume / 100.0)) } } catch { Log ('volume: ' + $_) }
try {
  # (never New-Item -Force on an existing key: it deletes the key with its values and subkeys -- review 28 Nov)
  if (-not (Test-Path -LiteralPath $toastKey)) { New-Item -Path $toastKey | Out-Null }
  Set-ItemProperty -Path $toastKey -Name ToastEnabled -Value 0 -Type DWord
} catch { Log ('notifications: ' + $_) }
try { $state.minimized = @([EmmaRoom.Win]::Minimize((Keep-Pids), $only)) } catch { Log ('windows: ' + $_) }
Save-State $state
Log ('holding the room: minimized ' + @($state.minimized).Count + ' window(s)')
$lastFail = $null

while ($true) {
  if (Test-Path -LiteralPath $stopFile) { break }
  if (-not (Get-Process -Id $agentPid -ErrorAction SilentlyContinue)) { Log 'the agent is gone'; break }
  try {
    # the sessions first, then whose: a session's process exists before the keep list is read
    $sessions = [EmmaRoom.Audio]::Sessions()
    $keep = Keep-Pids
    $changed = $false
    $named = @()
    if ($keep.Count) {
      foreach ($s in $sessions) {
        if ($keep.Contains($s.Pid)) {
          # hers: never muted -- Windows gives a new sound of her browser the mute this keeper set on the same browser
          if ($s.Muted -and [EmmaRoom.Audio]::SetSessionMute($s.Id, $false)) { Log 'her sound came up muted: unmuted' }
          continue
        }
        if (-not (In-Scope $s.Pid) -or (@($state.muted) -contains $s.Id)) { continue }
        $path = Exe-Of $s.Pid
        $leaf = $(if ($path) { [IO.Path]::GetFileNameWithoutExtension($path).ToLowerInvariant() } else { '' })
        # never a browser of her kind (28 Nov 19:14: a sound began the very second her page dropped and was muted --
        # if that was hers reloading, the films go silent on the big screen; Windows also hands a browser's mute to her
        # next sounds). A guest's YouTube plays on; her window is over it.
        if ($browsers -contains $leaf) { continue }
        if ($s.Muted) {
          # muted before the show: the owner's choice, left alone; a new one muted because this keeper muted that
          # program (Windows' memory of it): its own
          if ($path -and -not (@($state.premuted) -contains $s.Id) -and (@($state.paths) -contains $path)) {
            $state.muted = @($state.muted) + $s.Id; $changed = $true
          }
          continue
        }
        if ([EmmaRoom.Audio]::SetSessionMute($s.Id, $true)) {
          $state.muted = @($state.muted) + $s.Id
          if ($path -and -not (@($state.paths) -contains $path)) { $state.paths = @($state.paths) + $path }
          $changed = $true
          $named += $(if ($leaf) { $leaf } elseif ([uint32]$s.Pid -eq 0) { 'system sounds' } else { 'pid ' + $s.Pid })
        }
      }
    }
    # (which program: a process name, never a window title -- /health shows this line)
    if ($changed) {
      Save-State $state
      Log ('muted ' + @($state.muted).Count + ' other sound(s)' + $(if (@($named).Count) { ' -- ' + ((@($named) | Select-Object -Unique) -join ', ') } else { '' }))
    }
  } catch { if (-not $lastFail -or ((Get-Date) - $lastFail).TotalSeconds -ge 60) { Log ('look: ' + $_); $lastFail = Get-Date } }
  Start-Sleep -Milliseconds 1500
}
Put-Back $state
Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $stopFile -Force -ErrorAction SilentlyContinue
Log 'put the room back'
Linger $state
"""

#: A program muted during the show that quits is watched for this long after the close (it starts muted otherwise).
OWN_LINGER_S = 1800


def _own_volume() -> int:
    """ROOM_AGENT_SCREEN_VOLUME 0-100 = the master volume while Emma is up; unset / not a number = keep its level."""
    raw = os.getenv("ROOM_AGENT_SCREEN_VOLUME", "").strip()
    try:
        v = int(float(raw))
    except ValueError:
        return -1
    return max(0, min(100, v))


def _own_paths(token: str = "") -> tuple[Path, Path, Path]:
    """(this keeper's stop file, the state file, the log). A stop file per keeper: a close the old keeper has not seen
    yet must not be undone by the next open (review 28 Nov: two keepers held the room)."""
    stop = LOG_DIR / ("emma-screen-own.%s.stop" % token if token else "emma-screen-own.stop")
    return stop, LOG_DIR / "emma-screen-own.json", LOG_DIR / "emma-screen-own.log"


def _ps_quote(text: str) -> str:
    return str(text).replace("'", "''")


def _own_script(agent_pid: int, volume: int, *, mode: str = "hold", only: tuple = (), token: str = "",
                delta: int = 0) -> str:
    """`mode`: hold (the show) / check (read only) / putback (a state left behind) / volume (the master volume: `volume`
    0-100 sets it, else `delta` points, else read -- emma_screen_volume). `only`: these processes alone are
    muted / minimized -- a check of the whole keeper on a PC whose other programs must not be touched (the robot's
    tests); () = every other program (the hall laptop)."""
    stop, state, log = _own_paths(token)
    keep = ", ".join("'%s'" % _ps_quote(p) for p in (EMMA_SCREEN_PROFILE, GLOBE_PROFILE))
    only_ps = ("$(& { $h = New-Object 'System.Collections.Generic.HashSet[uint32]'; foreach ($x in @(%s)) "
               "{ [void]$h.Add([uint32]$x) }; ,$h })" % ", ".join(str(int(x)) for x in only)) if only else "$null"
    return (_OWN_PS.replace("__CS__", _OWN_CS.strip("\n"))
            .replace("__KEEP__", keep).replace("__VOLUME__", str(int(volume))).replace("__DELTA__", str(int(delta)))
            .replace("__AGENT__", str(int(agent_pid)))
            .replace("__STOP__", _ps_quote(stop)).replace("__STATE__", _ps_quote(state)).replace("__LOG__", _ps_quote(log))
            .replace("__MODE__", mode).replace("__ONLY__", only_ps).replace("__LINGER__", str(int(OWN_LINGER_S))))


def _own_command(script: str, name: str = "emma-screen-own.ps1") -> list[str]:
    """The script in a file of the agent's own folder, run by a short loader (the whole script is past Windows' 32,767
    character command line once encoded; a scriptblock from text is not stopped by the machine's execution policy, a
    -File script can be)."""
    import base64

    path = LOG_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8-sig")
    loader = "& ([scriptblock]::Create((Get-Content -LiteralPath '%s' -Raw -Encoding UTF8)))" % _ps_quote(path)
    return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(loader.encode("utf-16-le")).decode("ascii")]


def _own_spawn(script: str, name: str):
    import subprocess

    return subprocess.Popen(_own_command(script, name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _own_room_start() -> bool:
    """Start the keeper (one: a re-open while it holds the room keeps it; a keeper still putting back after a close is
    waited for by the new one). Never raises."""
    if not (WINDOWS and OWN_ROOM):
        return False
    try:
        proc = _own["proc"]
        if proc is not None and proc.poll() is None and not _own.get("stopped"):
            return True                                  # (a re-open while it holds the room)
        import secrets

        token = secrets.token_hex(4)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _own["proc"] = _own_spawn(_own_script(os.getpid(), _own_volume(), token=token), "emma-screen-own.%s.ps1" % token)
        _own["token"], _own["stopped"] = token, False
        return True
    except Exception:                                    # noqa: BLE001 -- the screen opens either way
        logger.exception("could not take the room for the Emma screen")
        return False


def _own_room_stop() -> bool:
    """Ask the keeper to put the room back -- its own stop file -- and return at once (it does so within ~1.5 s; the
    robot's close has 4-10 s and must not wait on it). Never raises."""
    if not WINDOWS:
        return False
    try:
        token = _own.get("token") or ""
        if not token:
            return False                                 # (no keeper of this agent: one of an earlier agent ends with it)
        stop = _own_paths(token)[0]
        stop.parent.mkdir(parents=True, exist_ok=True)
        stop.write_text("stop", encoding="ascii")
        _own["stopped"] = True                           # (round 2: a re-open in its linger got no keeper at all)
        return True
    except Exception:                                    # noqa: BLE001
        logger.exception("could not give the room back")
        return False


def _own_room_putback_left() -> bool:
    """At the agent's boot: a state file a keeper left behind (killed, the PC down mid-show) is put back now -- not at
    the next show (the notifications setting outlives a reboot). Never raises."""
    if not (WINDOWS and _own_paths()[1].is_file()):
        return False
    try:
        _own_spawn(_own_script(os.getpid(), -1, mode="putback"), "emma-screen-own-putback.ps1")
        return True
    except Exception:                                    # noqa: BLE001
        logger.exception("could not put back what the last keeper left")
        return False


#: Video players CLOSED (not minimized) when Emma's screen opens. Owner 28 Nov ~18:30: the hall's logo clip, playing in
#: Media Player on the laptop, stayed on the big screen over her page -- "ปิดโปรแกรมคลิปทิ้งเลย". A player holds no work to
#: lose. ROOM_AGENT_CLOSE_PLAYERS = process names without .exe, comma separated; "" = none. Only with OWN_ROOM.
#: Microsoft.Media.Player = Windows 11's Media Player, Video.UI = Movies & TV, wmplayer = the old Windows Media Player.
#: Never closed whatever the setting says (review 28 Nov): the everyday browser, this agent, the Windows shell.
_NEVER_CLOSE = {"chrome", "msedge", "firefox", "python", "pythonw", "py", "explorer", "powershell", "pwsh", "cmd",
                "conhost", "svchost", "csrss", "winlogon", "dwm", "lsass", "services", "smss", "wininit", "system"}
#: The two players found also by their package folder (their exe names on that Windows are not checkable here: neither is
#: installed on the dev PC) -- only while their name is in the list.
_PLAYER_PACKAGES = {"microsoft.media.player": "Microsoft.ZuneMusic_", "video.ui": "Microsoft.ZuneVideo_"}


def _player_names(raw: str) -> tuple:
    """Plain process names only (they go into a PowerShell line), never one of _NEVER_CLOSE."""
    return tuple(n.strip() for n in (raw or "").split(",")
                 if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", n.strip()) and n.strip().lower() not in _NEVER_CLOSE)


CLOSE_PLAYERS = _player_names(os.getenv("ROOM_AGENT_CLOSE_PLAYERS", "Microsoft.Media.Player,Video.UI,wmplayer,vlc"))


def _close_players_script(names: tuple) -> str:
    """Close each, print the name of each one that really closed (an elevated player the agent cannot stop is not
    reported closed -- review 28 Nov)."""
    pkgs = [_PLAYER_PACKAGES[n.lower()] for n in names if n.lower() in _PLAYER_PACKAGES]
    by_pkg = (" + @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and (%s) })"
              % " -or ".join("$_.Path -like '*\\WindowsApps\\%s*'" % _ps_quote(p) for p in pkgs)) if pkgs else ""
    return ("$p = @(Get-Process -Name @(%s) -ErrorAction SilentlyContinue)%s; "
            "$done = @(); foreach ($x in $p) { try { Stop-Process -Id $x.Id -Force -ErrorAction Stop; "
            "$done += $x.ProcessName } catch {} }; $done | Sort-Object -Unique"
            % (", ".join("'%s'" % _ps_quote(n) for n in names), by_pkg))


def _close_players() -> list[str]:
    """Close every running video player of CLOSE_PLAYERS (force: a player asks nothing worth keeping). Returns the
    process names closed. Never raises; at most ~10 s (it runs beside the screen's open, not before it)."""
    if not (WINDOWS and OWN_ROOM and CLOSE_PLAYERS):
        return []
    try:
        import base64
        import subprocess

        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                              base64.b64encode(_close_players_script(CLOSE_PLAYERS).encode("utf-16-le")).decode("ascii")],
                             capture_output=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        closed = [x.strip() for x in (out.stdout or b"").decode("utf-8", "replace").splitlines() if x.strip()]
        if closed:
            logger.info("Emma screen: closed the video player(s) %s", ", ".join(closed))
        _own["players_closed"] = closed
        return closed
    except Exception:                                    # noqa: BLE001 -- the screen opens either way
        logger.exception("could not close the video players")
        return []


#: Browsers CLOSED when Emma's screen opens -- every one that is not hers. Owner 29 Nov 2026 (the hall laptop): the staff
#: play music in Edge / Chrome, and the keeper never mutes her kind of browser (28 Nov 19:14: her own page's sound was
#: muted as it dropped), so the music played on under her screen -- "อยากให้ปิดเวลากดเปิดจอใหญ่ในลิ้งของเรา". Two guards
#: keep hers: its profile (EMMA_SCREEN_PROFILE / GLOBE_PROFILE in the command line, and every process under one of those)
#: AND its age -- only a process that began BEFORE this open is closed, so her window starting meanwhile never can be.
#: Force, like the players: the tabs they had open are gone (the owner's choice over muting them) -- so OFF unless the
#: machine's .env says so (review 29 Nov: on by default it would close browsers on every room PC with OWN_ROOM, where
#: somebody's work may be open; the hall laptop's package sets it). Only once her window has started (a failed open
#: closes nothing), and every pid is checked again right before it is stopped (a pid freed and given to a new process
#: meanwhile is not that browser). A process list that cannot be read closes nothing. ROOM_AGENT_CLOSE_BROWSERS = exe
#: names without .exe, comma separated (the hall laptop: chrome,msedge); "" = none. Only with OWN_ROOM, like the players.
_NEVER_CLOSE_BROWSER = _NEVER_CLOSE - {"chrome", "msedge", "firefox"}


def _browser_names(raw: str) -> tuple:
    """Plain process names only (they go into a PowerShell line), never this agent or the Windows shell."""
    return tuple(n.strip() for n in (raw or "").split(",")
                 if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", n.strip()) and n.strip().lower() not in _NEVER_CLOSE_BROWSER)


CLOSE_BROWSERS = _browser_names(os.getenv("ROOM_AGENT_CLOSE_BROWSERS", ""))


def _filetime_now() -> int:
    """Now as a Windows FILETIME (100 ns since 1601, UTC) -- what PowerShell's [DateTime]::FromFileTimeUtc reads."""
    return int((time.time() + 11644473600) * 10_000_000)


def _close_browsers_script(names: tuple, since: int) -> str:
    """Close every process of `names` that is not Emma's (or the globe's) browser and began before `since` (a FILETIME):
    the top process of each browser first, then what is left of it. Prints the name of each that really closed."""
    keep = ", ".join("'%s'" % _ps_quote(p) for p in (EMMA_SCREEN_PROFILE, GLOBE_PROFILE))
    where = " OR ".join("Name='%s.exe'" % _ps_quote(n) for n in names)
    return (
        "$keepDirs = @(%s); $since = [DateTime]::FromFileTimeUtc(%d); "
        "$all = @(Get-CimInstance Win32_Process -Filter \"%s\" -ErrorAction Stop); "
        "$keep = New-Object 'System.Collections.Generic.HashSet[uint32]'; "
        "foreach ($p in $all) { if ($p.CommandLine) { foreach ($d in $keepDirs) { "
        "if ($p.CommandLine.Contains($d)) { [void]$keep.Add([uint32]$p.ProcessId) } } } }; "
        "do { $n = $keep.Count; foreach ($p in $all) { if ($keep.Contains([uint32]$p.ParentProcessId)) "
        "{ [void]$keep.Add([uint32]$p.ProcessId) } } } while ($keep.Count -ne $n); "
        "$ids = @{}; foreach ($p in $all) { $ids[[uint32]$p.ProcessId] = $true }; "
        "$go = @($all | Where-Object { -not $keep.Contains([uint32]$_.ProcessId) -and $_.CreationDate "
        "-and $_.CreationDate.ToUniversalTime() -lt $since }); "
        "$tops = @($go | Where-Object { -not $ids.ContainsKey([uint32]$_.ParentProcessId) }); "
        "$rest = @($go | Where-Object { $ids.ContainsKey([uint32]$_.ParentProcessId) }); "
        "$done = @(); foreach ($x in @($tops + $rest)) { try { "
        "$cur = Get-Process -Id $x.ProcessId -ErrorAction Stop; "
        "if ($cur.StartTime.ToUniversalTime() -lt $since) { $cur | Stop-Process -Force -ErrorAction Stop; "
        "$done += [IO.Path]::GetFileNameWithoutExtension($x.Name) } } catch {} }; $done | Sort-Object -Unique"
        % (keep, int(since), where))


def _close_browsers(since: int) -> list[str]:
    """Close every browser of CLOSE_BROWSERS that is not hers and began before `since`. Returns the names closed. Never
    raises; at most ~15 s, beside the screen's open."""
    if not (WINDOWS and OWN_ROOM and CLOSE_BROWSERS):
        return []
    try:
        import base64
        import subprocess

        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                              base64.b64encode(_close_browsers_script(CLOSE_BROWSERS, since).encode("utf-16-le"))
                              .decode("ascii")],
                             capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        closed = [x.strip() for x in (out.stdout or b"").decode("utf-8", "replace").splitlines() if x.strip()]
        if closed:
            logger.info("Emma screen: closed the browser(s) %s", ", ".join(closed))
        _own["browsers_closed"] = closed
        return closed
    except Exception:                                    # noqa: BLE001 -- the screen opens either way
        logger.exception("could not close the other browsers")
        return []


def _close_players_soon():
    """_close_players off the open's reply: the robot gives the whole open 10 s and a cold PowerShell is ~2.5 s, after
    `_emma_windows`'s own (review 28 Nov). The player dies within seconds; her window comes up over it meanwhile."""
    if not (WINDOWS and OWN_ROOM and CLOSE_PLAYERS):
        return None
    import threading

    t = threading.Thread(target=_close_players, name="emma-screen-players", daemon=True)
    t.start()
    _own["players_thread"] = t
    return t


def _close_browsers_soon(since: int):
    """_close_browsers off the open's reply, once her window has started (`since`: the open's own start, a FILETIME)."""
    if not (WINDOWS and OWN_ROOM and CLOSE_BROWSERS):
        return None
    import threading

    t = threading.Thread(target=_close_browsers, args=(since,), name="emma-screen-browsers", daemon=True)
    t.start()
    _own["browsers_thread"] = t
    return t


def own_room_status() -> dict:
    """For /health: is the keeper on, is one holding the room now, its last log lines and the players last closed.
    /health has no login: a log line keeps its time and what happened, never the error's text (which can carry a
    local path with the account's name -- review 28 Nov)."""
    try:
        log = _own_paths()[2]
        lines = log.read_text(encoding="utf-8-sig", errors="replace").strip().splitlines()[-6:] if log.is_file() else []
    except OSError:
        lines = []
    # (the keeper's own lines are kept whole -- "holding the room: minimized 2 window(s)", "muted 3 other sound(s) --
    # vlc" -- an error line loses everything after its first ": ")
    own = ("holding the room", "muted ", "put the room back", "watching ", "unmuted ", "her sound ", "a new keeper",
           "put back a state", "the agent is gone", "waiting for ", "still muted")
    tail = [ln if ln[20:].startswith(own) else ln.split(": ", 1)[0] for ln in lines]
    proc = _own.get("proc")
    return {"on": bool(OWN_ROOM), "holding": bool(proc is not None and proc.poll() is None and not _own.get("stopped")),
            "players": list(CLOSE_PLAYERS), "players_closed": list(_own.get("players_closed") or []),
            "browsers": list(CLOSE_BROWSERS), "browsers_closed": list(_own.get("browsers_closed") or []), "log": tail}


def own_room_check() -> dict:
    """What the keeper would do now, changing nothing: the audio sessions (whose, muted, kept as Emma's), the master
    volume, how many windows it would minimize. For a check on the hall laptop before the show."""
    if not WINDOWS:
        return _unsupported("own_room_check")
    import subprocess

    out = subprocess.run(_own_command(_own_script(os.getpid(), _own_volume(), mode="check"), "emma-screen-own-check.ps1"),
                         capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return json.loads((out.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": "the check did not answer",
                "detail": (out.stderr or b"").decode("utf-8", "replace").strip()[-300:]}


#: One tap of the cards page's "เสียงจอใหญ่ − / +": this many points of this laptop's master volume (0-100).
SCREEN_VOLUME_STEP = 10
_volume_lock = threading.Lock()


def emma_screen_volume(step: str = "", level: str = "") -> dict:
    """This laptop's master volume -- every sound of the hall at once: her voice, the films, the walk's and the logo's
    music, the globe's sound (owner 1 Dec ~07:50, "ทั้งหมดของจอใหญ่ทีเดียว"). `step` up / down = SCREEN_VOLUME_STEP
    points; `level` 0-100 = that; neither = read. {"ok", "volume" 0-100, "mute"}. One at a time (two quick taps must not
    both read the old level). The keeper puts the master volume back at the close only when ROOM_AGENT_SCREEN_VOLUME set
    it at the open -- then the show's level is the show's."""
    if not WINDOWS:
        return _unsupported("emma_screen_volume")
    target, delta = -1, 0
    if str(level).strip():
        try:
            target = max(0, min(100, int(float(str(level)))))
        except (ValueError, OverflowError):              # ("inf": review 1 Dec)
            return {"ok": False, "error": "level is 0-100"}
    elif step in ("up", "down"):
        delta = SCREEN_VOLUME_STEP if step == "up" else -SCREEN_VOLUME_STEP
    elif str(step).strip():
        return {"ok": False, "error": "step is up or down"}
    import subprocess

    with _volume_lock:
        out = subprocess.run(_own_command(_own_script(os.getpid(), target, mode="volume", delta=delta),
                                          "emma-screen-volume.ps1"),
                             capture_output=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        said = json.loads((out.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-1])
        return {"ok": True, "volume": int(round(float(said["master_volume"]) * 100)), "mute": bool(said["master_mute"])}
    except (ValueError, IndexError, KeyError, TypeError):
        return {"ok": False, "error": "the volume did not answer",
                "detail": (out.stderr or b"").decode("utf-8", "replace").strip()[-300:]}


def emma_screen_open(url: str, display: str = "") -> dict:
    """Put the robot's face page up full screen (replacing one already up),
    on `display` (the robot's table says which: '' = the primary)."""
    if not WINDOWS:
        return _unsupported("emma_screen_open")
    if not _emma_page(url):
        return {"ok": False, "error": "not the robot face page",
                "instruction": "เปิดได้เฉพาะหน้าจอของหุ่น ให้บอกตรงๆ ห้ามบอกว่าเปิดแล้ว"}
    browser = _emma_browser()
    if not browser:
        return {"ok": False, "error": "no Chrome or Edge on this machine",
                "instruction": "เครื่องในห้องนี้ไม่มีเบราว์เซอร์ที่ใช้ได้ ให้บอกตรงๆ ห้ามบอกว่าเปิดแล้ว"}
    screen = _pick_display(display)
    if screen is None:
        return {"ok": False, "error": "no such display", "displays": [d["device"] for d in displays()],
                "instruction": "เครื่องในห้องนั้นไม่มีจอตามที่ตั้งไว้ ให้บอกตรงๆ ห้ามบอกว่าเปิดแล้ว"}
    import subprocess

    since = _filetime_now()          # (before her window: only a browser older than this open is ever closed)
    _emma_windows(close=True)        # one window, never a second on top of the first
    players = _close_players_soon()  # (the hall's clip player closed beside her window -- owner 28 Nov ~18:30)
    EMMA_SCREEN_PROFILE.mkdir(parents=True, exist_ok=True)
    _prepare_profile()
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        where = "--window-position=%d,%d" % (screen["x"] + screen["width"] // 4, screen["y"] + screen["height"] // 4)
        proc = subprocess.Popen([browser, "--user-data-dir=%s" % EMMA_SCREEN_PROFILE, *_EMMA_FLAGS, where, url.strip()],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags)
    except OSError as exc:
        return {"ok": False, "error": "could not start the browser", "detail": str(exc),
                "instruction": "เปิดหน้าจอไม่สำเร็จ ให้บอกตรงๆ ห้ามบอกว่าเปิดแล้ว"}
    import threading

    # the browsers the staff play music in (owner 29 Nov) -- only now that hers has started: a failed open closes nothing
    browsers = _close_browsers_soon(since)
    # Off the reply: the window takes a second or two to appear.
    threading.Thread(target=_bring_to_front, args=(proc.pid,), kwargs={"display": screen},
                     name="emma-screen-front", daemon=True).start()
    try:
        monitor("on")                # a display asleep would show nothing
    except Exception:                # best effort: the window is up either way
        logger.exception("could not wake the display")
    _keep_display_on(True)
    room = _own_room_start()         # (the screen and the sound are hers until it closes -- owner 28 Nov)
    return {"ok": True, "opened": "emma_screen", "browser": Path(browser).stem, "display": screen["device"],
            "room": room, "closing_players": players is not None, "closing_browsers": browsers is not None}


def emma_screen_close() -> dict:
    """Take the robot's face page down. Nothing up is not an error."""
    if not WINDOWS:
        return _unsupported("emma_screen_close")
    closed = _emma_windows(close=True)
    _keep_display_on(False)
    _own_room_stop()                 # (after the window: what it minimized comes back under nothing)
    return {"ok": True, "closed": "emma_screen" if closed else "nothing_open"}


# ==================== the globe's clip (owner 26 Nov ~13:20) ====================
# "ตอนที่หุ่นลูกโลก ... เปิดคลิปลูกโลกที่ให้มิกิเอามือแตะ ก็คือโน๊ตบุคเครื่องนี้" (MARKETING_EMW drives the LED globe), "เล่นรอบเดียว".
# The clip is THIS machine's own file (ROOM_AGENT_GLOBE_CLIP, put here by the room package's --globe-clip): nothing
# streams over the venue's Wi-Fi when the hand goes on the globe. A kiosk window of its own profile (never the Emma
# screen's) shows a local page of this agent (`/globe/*`, answered to this machine only) that holds the clip in memory,
# paused on its first frame (`globe_ready`), and plays it once on `globe_play` -- the page asks this agent for the word
# every 100 ms, so it starts within that of the robot's press. It holds the last frame when it ends; `globe_close` takes
# the window down. The sound is the presentation laptop's (the robot's hall page), started by the same press.

GLOBE_CLIP = os.getenv("ROOM_AGENT_GLOBE_CLIP", "").strip()


def _from_s_env() -> float:
    try:
        v = float(os.getenv("ROOM_AGENT_GLOBE_FROM_S", "8") or 0)
    except ValueError:
        return 8.0
    return v if 0.0 <= v <= 60.0 else 8.0


#: Where `globe_play` starts the clip (owner 28 Nov, the hand's burst at 0:08: "ให้เริ่มตรงนี้เลย"). The picture held before
#: the press is still the clip's FIRST frame (a snapshot over the player, which waits parked at this second: no seek when
#: the hand goes on the globe -- a seek there decodes from the 0:05 keyframe, ~0.1-0.5 s). Said in every answer
#: (`from_s`): the robot starts the hall's sound from the same second. A clip shorter than this + 1 s plays from 0:00.
GLOBE_FROM_S = _from_s_env()
#: The globe's loop clips (owner 26 Nov ~21:10 "ตอนโชว์เสร็จอาจจะเปิดคลิปพวกนี้รันระหว่างนั้นยาวๆ ในการ์ดก็ให้กดสามารถเลือกว่าจะ
#: โชว์อันไหนด้วย"): a folder of this machine's own *.mp4 (the room package's --globe-loop). A file's name is its id (a-z 0-9 _
#: only -- anything else is never listed); the robot chooses from the ids `globe_status` lists, never by path.
GLOBE_LOOPS = os.getenv("ROOM_AGENT_GLOBE_LOOPS", "").strip()
_LOOP_ID = re.compile(r"^[a-z0-9_]{1,32}$")
#: Every loop clip in turn (owner 28 Nov: "ทำเป็นคลิปวน ... เพิ่มปุ่มวนมาพอ", then on the single-clip buttons "จบคลิปแล้วไม่ไปคลิปอื่น"):
#: one word that plays them all, each once from its start, the next on its end, round and round -- the card-4 show clip is
#: never among them (it is not in the loops folder). Not an id (`_LOOP_ID` has no '*'): no file can take its place.
GLOBE_LOOP_ALL = "*"
GLOBE_PROFILE = LOG_DIR / "globe-screen"
#: The page's word (`seq` moves on every command) and what it last said back (loading / loaded / playing / ended /
#: stopped / error) and when (time.monotonic()).
GLOBE: dict = {"seq": 0, "cmd": "idle", "arg": "", "report": None, "report_at": 0.0, "polled_at": 0.0,
               # the window last launched (time.monotonic(), the seq it was launched at, ready/black/loop and the loop)
               # and who gave the last word (robot = /do: the robot's card 4 or the console; staff = /globe/control)
               "launch_at": 0.0, "launch_seq": 0, "launch_mode": "", "launch_arg": "", "by": None}
#: Two commanders since 27 Nov (the robot's /do and the staff page), each run in a worker thread: one writer of the page's
#: word at a time (two words with one seq = the page takes one of them), and one window open/close at a time (two opens at
#: once = two Chromes on one profile -- the second turns into a tab of the first: two pages asking for words).
_GLOBE_LOCK = threading.RLock()
#: Whose word it is ("robot" unless the staff page says otherwise -- asyncio.to_thread carries it into the worker).
_COMMANDER: contextvars.ContextVar = contextvars.ContextVar("globe_commander", default="robot")
#: A window launched this recently that has not said a word yet is STARTING (Chrome takes 1-3 s on a cold laptop), not
#: gone: it reads "loading", and an open of the same kind is that window -- not another launch that kills it (review 27 Nov:
#: staff tapped play on "not open" a second after "เปิดคลิปค้างไว้", and the robot's card 4 after a staff open, both relaunched).
GLOBE_START_S = 20.0
#: The page asks for the word every 100 ms; silent this long = its window is gone (closed by a person, the browser
#: died) -- whatever it said last. 26 Nov 15:08: it had said 'ended', the window had been closed since, and a press
#: "played" into nothing while the robot's card said it was ready.
PAGE_GONE_S = 2.5
#: The states the page reports (`black` = the clip loaded, the globe black: owner 26 Nov ~15:10 "เพิ่มให้เปิดจอดำด้วยได้ไหม
#: บางทีตอนยังไม่โชว์จะให้มันจอดำไว้")
GLOBE_STATES = ("loading", "loaded", "black", "playing", "ended", "stopped", "error", "looping")
#: The globe window's title -- how `_bring_to_front` finds it (by title, not by pid: Edge's window is another process's).
GLOBE_TITLE = "Emma globe"
#: The globe's kiosk keeps loading and playing when another window covers it (Edge did not load the clip in an occluded
#: window until somebody clicked it, 26 Nov).
GLOBE_FLAGS = ("--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
               "--disable-background-timer-throttling")
_GLOBE_PAGE_T = """<!doctype html><html><head><meta charset="utf-8"><title>Emma globe</title>
<style>html,body{margin:0;height:100%;background:#000;overflow:hidden;cursor:none}
video,canvas{position:fixed;inset:0;width:100%;height:100%;object-fit:contain;background:#000}
#k{position:fixed;inset:0;background:#000;z-index:1}</style></head>
<body><video id="v" muted playsinline preload="auto"></video><canvas id="p" hidden></canvas><div id="k" hidden></div>
<script>
var v = document.getElementById('v'), k = document.getElementById('k'), seq = null;
// owner 28 Nov ("ให้เริ่มตรงนี้เลย"): a play starts the show's clip at FROM_S (GLOBE_FROM_S); the hand picture held before it
// is still the clip's first frame -- `p`, a snapshot of it over the player, which waits PARKED at FROM_S (no seek when the
// hand goes on the globe). A clip too short for FROM_S plays from 0:00, held on its own first frame as before.
var FROM_S = __FROM_S__, p = document.getElementById('p'), snapped = false, parked = false;
function from() { return snapped && isFinite(v.duration) && v.duration > FROM_S + 1 ? FROM_S : 0; }
function snap() {
  snapped = false;
  try {
    p.width = v.videoWidth; p.height = v.videoHeight;
    p.getContext('2d').drawImage(v, 0, 0, p.width, p.height);
    snapped = p.width > 0 && p.height > 0;
  } catch (e) { snapped = false; }
}
function hold(then) {
  // the hand picture up (the first frame: the snapshot, or the player itself on 0:00), the player parked where a play
  // starts, then `then` -- unless another word took the player meanwhile
  var f = from(), my = gen;
  parked = false;
  v.pause();
  p.hidden = !(f > 0);
  if (Math.abs(v.currentTime - f) < 0.01) { parked = true; then(); return; }
  v.addEventListener('seeked', function () { if (my !== gen) return; parked = true; then(); }, {once: true});
  v.currentTime = f;
}
function start() {
  // a play: from where it is parked -- or, not parked (a word straight after a load), from FROM_S now
  var f = from();
  p.hidden = true;
  if (!parked || Math.abs(v.currentTime - f) > 0.05) v.currentTime = f;
  parked = false;
  v.play().catch(function () { say('error'); });
}
// the show's clip (the hand picture, played once by card 4) is held in memory as `clipUrl`; `loaded` = it is in the player
// now. `mode` = the name of a loop clip in the player instead (owner 26 Nov ~21:10), null = the show's clip. `gen` moves
// on every word that takes the player: a load started for an older word does nothing when it lands.
var clipUrl = null, clipFailed = false, loaded = false, mode = null, gen = 0, pending = null, loops = {};
// `*` (GLOBE_LOOP_ALL, owner 28 Nov): every loop clip in turn -- `cycle` = {list, i, misses} while the round goes; `now` = the
// loop clip in the player, said in every report (the cards show which one is on). In a round only the clip playing and the
// next one are held in memory (all six were ~430 MB beside the show's clip).
var ALL = '*', cycle = null, now = null;
// black (`?dark=1`, globe_black): the clip loads under a black cover -- the globe stays black until shown or played
var dark = /[?&]dark=1/.test(location.search);
// a window opened on a loop (`?loop=<id>`, globe_loop with no window up)
var first = (location.search.match(/[?&]loop=([a-z0-9_]{1,32}|[*])/) || [])[1] || null;
k.hidden = !dark;
function say(state) {
  // `from`: where a play of the show's clip starts (the robot starts the hall's sound there) -- known once it is in the player
  var at = mode === null && loaded ? from() : undefined;
  fetch('/globe/report', {method: 'POST', headers: {'Content-Type': 'application/json'},
                          body: JSON.stringify({state: state, seq: seq, from: at, all: true,
                                                now: mode !== null ? now : undefined})}).catch(function () {});
}
function still() { return dark ? 'black' : 'loaded'; }
function load(url, then) {
  // `url` into the player; `then` once its first frame is there -- unless a newer word took the player since
  var my = ++gen;
  v.addEventListener('loadeddata', function () { if (my === gen) then(); }, {once: true});
  v.src = url;
}
function reveal(then) {
  // the show's clip in the player, paused on its first frame, then `then` (back from a loop: its blob again, no fetch)
  if (mode === null && loaded) { then(); return; }
  var wasLoop = mode !== null;
  mode = null; cycle = null; now = null;
  v.loop = false;
  if (clipFailed) { say('error'); return; }
  if (!clipUrl) {
    // still on its way from this machine's disk -- and no loop left going round meanwhile (review 26 Nov: it went on, and
    // its end read as the show clip's 'ended')
    gen++; pending = then;
    if (wasLoop) { v.pause(); v.removeAttribute('src'); v.load(); }
    return;
  }
  loaded = false;
  // (just loaded: on its first frame -- the snapshot of it taken now)
  load(clipUrl, function () { v.pause(); snap(); loaded = true; then(); });
}
function loopUrl(name) {
  // a loop clip read once from this machine's disk, kept in memory -- the read itself is kept: the same loop asked again
  // while it loads is not read (and held in memory) twice (review)
  if (!loops[name]) {
    loops[name] = fetch('/globe/loop/' + name + '?t=' + Date.now(), {cache: 'no-store'}).then(function (r) {
      if (!r.ok) throw new Error(r.status); return r.blob();
    }).then(function (b) { return URL.createObjectURL(b); });
    loops[name].catch(function () { delete loops[name]; });   // a failed read is tried again on the next word
  }
  return loops[name];
}
function playLoop(name, round, my, failed) {
  // `name` in the player from its start, silent: round and round (`round`), or once -- its end is the round's next
  loopUrl(name).then(function (url) {
    if (my !== gen) return;                                   // another word took the player meanwhile
    v.loop = round; now = name;
    load(url, function () {
      dark = false; k.hidden = true; p.hidden = true; parked = false; v.currentTime = 0;
      v.play().catch(function () { say('error'); });
    });
  }, function () { if (my === gen) failed(); });
}
function goRound(name) {
  // one of this machine's loop clips, round and round, silent (owner 26 Nov ~21:10)
  mode = name; loaded = false; pending = null; cycle = null; now = null;
  var my = ++gen;
  v.pause();
  say('loading');
  playLoop(name, true, my, function () { say('error'); });
}
function goAll() {
  // every loop clip in turn (GLOBE_LOOP_ALL), in this machine's order -- the list read now, from the agent
  mode = ALL; loaded = false; pending = null; cycle = null; now = null;
  var my = ++gen;
  v.pause();
  say('loading');
  fetch('/globe/loops?t=' + Date.now(), {cache: 'no-store'}).then(function (r) {
    if (!r.ok) throw new Error(r.status); return r.json();
  }).then(function (j) {
    if (my !== gen) return;
    var list = ((j && j.loops) || []).filter(function (id) { return /^[a-z0-9_]{1,32}$/.test(id); });
    if (!list.length) { say('error'); return; }
    cycle = {list: list, i: -1, misses: 0};
    next();
  }).catch(function () { if (my === gen) say('error'); });
}
function next() {
  // the round's next clip; one that cannot be read or played is passed over (none of them = error)
  var c = cycle;
  if (!c) return;
  c.i = (c.i + 1) % c.list.length;
  playLoop(c.list[c.i], c.list.length === 1, ++gen, function () { missed(c); });
}
function missed(c) {
  if (cycle !== c) return;
  if (++c.misses >= c.list.length) { say('error'); return; }
  next();
}
say('loading');
// past the profile's HTTP cache: one URL serves whatever clip is set (26 Nov: v4's new clip, the old one still shown)
fetch('/globe/clip?t=' + Date.now(), {cache: 'no-store'}).then(function (r) { if (!r.ok) throw new Error(r.status); return r.blob(); }).then(function (b) {
  clipUrl = URL.createObjectURL(b);         // the whole clip in memory: nothing read while it plays
  if (mode !== null) return;                // a loop has the player: kept for the next show / play
  var then = pending || function () { hold(function () { say(still()); }); };
  pending = null;
  reveal(then);
}).catch(function () { clipFailed = true; if (mode === null) say('error'); });
if (first) { if (first === ALL) goAll(); else goRound(first); }
v.addEventListener('ended', function () {
  if (mode === null) say('ended');                          // the show's clip: the last frame stays
  else if (cycle) next();                                   // a round: the next clip
});
v.addEventListener('error', function () { if (cycle && v.getAttribute('src')) missed(cycle); });
v.addEventListener('playing', function () {
  say(mode === null ? 'playing' : 'looping');
  var c = cycle;
  if (!c || c.list.length < 2) return;
  c.misses = 0;
  // in a round: the next clip read while this one plays (no wait at its end), every other loop clip let go
  var after = c.list[(c.i + 1) % c.list.length];
  Object.keys(loops).forEach(function (id) {
    if (id === now || id === after) return;
    var gone = loops[id];
    delete loops[id];
    gone.then(function (url) { URL.revokeObjectURL(url); }, function () {});
  });
  loopUrl(after);
});
setInterval(function () {
  // every ask is also the agent's sign that this window is still up (PAGE_GONE_S)
  fetch('/globe/cmd', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (c) {
    if (seq === null) { seq = c.seq; return; }                 // a page opened after a word: only NEW words
    if (c.seq === seq) return;
    seq = c.seq;
    if (c.cmd === 'play') {
      reveal(function () { dark = false; k.hidden = true; start(); });
    } else if (c.cmd === 'stop') {
      reveal(function () { hold(function () { say('stopped'); }); });
    } else if (c.cmd === 'show' || c.cmd === 'black') {
      dark = c.cmd === 'black';
      k.hidden = !dark;                     // black at once; the hand picture once the show's clip is back in the player
      reveal(function () { hold(function () { say(still()); }); });
    } else if (c.cmd === 'loop' && c.arg === ALL) {
      goAll();
    } else if (c.cmd === 'loop' && /^[a-z0-9_]{1,32}$/.test(c.arg || '')) {
      goRound(c.arg);
    }
  }).catch(function () {});
}, 100);
</script></body></html>"""
GLOBE_PAGE = _GLOBE_PAGE_T.replace("__FROM_S__", repr(float(GLOBE_FROM_S)))


def _globe_file() -> Path | None:
    if not GLOBE_CLIP:
        return None
    path = Path(os.path.expandvars(GLOBE_CLIP))
    path = path if path.is_absolute() else ROOT / path
    return path if path.is_file() else None


def _globe_loops() -> dict[str, Path]:
    """This machine's loop clips by id (owner 26 Nov ~21:10): *.mp4 in ROOM_AGENT_GLOBE_LOOPS whose name is an id."""
    if not GLOBE_LOOPS:
        return {}
    folder = Path(os.path.expandvars(GLOBE_LOOPS))
    folder = folder if folder.is_absolute() else ROOT / folder
    if not folder.is_dir():
        return {}
    return {p.stem: p for p in sorted(folder.glob("*.mp4")) if _LOOP_ID.match(p.stem) and p.is_file()}


def _globe_alive() -> bool:
    """The page asked for the word within PAGE_GONE_S: its window is up."""
    return bool(GLOBE["polled_at"]) and time.monotonic() - GLOBE["polled_at"] <= PAGE_GONE_S


def _globe_starting() -> bool:
    """A window launched within GLOBE_START_S that has not said a word yet (GLOBE_START_S)."""
    return (bool(GLOBE.get("launch_at")) and GLOBE["report"] is None and not _globe_alive()
            and GLOBE["seq"] >= GLOBE.get("launch_seq", 0) and time.monotonic() - GLOBE["launch_at"] < GLOBE_START_S)


def _next_word(cmd: str, arg: str = "", **more) -> int:
    """The page's next word, one writer at a time (`_GLOBE_LOCK`); `more` = fields set with it. Returns its seq."""
    with _GLOBE_LOCK:
        seq = GLOBE["seq"] + 1
        GLOBE.update(seq=seq, cmd=cmd, arg=arg, by=_COMMANDER.get(), **more)
        return seq


def _globe_report() -> dict:
    age = time.monotonic() - GLOBE["report_at"] if GLOBE["report"] else None
    # a word from a page that stopped asking is not what the globe shows: its window is gone -- unless it is a window
    # still starting (GLOBE_START_S): "loading", never "not_open" (a press on "not_open" would launch another)
    page = GLOBE["report"] if GLOBE["report"] and _globe_alive() else "loading" if _globe_starting() else None
    clip = _globe_file()
    return {"page": page or "not_open", "page_age_s": None if age is None else round(age, 1),
            "cmd": GLOBE["cmd"], "clip": clip is not None,
            # which clip (26 Nov: v3's and v4's agents are the same code -- the clip is what differs)
            "clip_name": clip.name if clip is not None else None,
            "clip_bytes": clip.stat().st_size if clip is not None else None,
            # the loop clips the robot may choose from, and the one going round (owner 26 Nov ~21:10)
            "loops": sorted(_globe_loops()),
            "loop": GLOBE["arg"] if page == "looping" and GLOBE["cmd"] == "loop" else None,
            # every loop clip in turn (owner 28 Nov): this agent can (`cycle`), and the clip on now in a round
            "cycle": True,
            "loop_now": GLOBE.get("now") if page == "looping" and GLOBE["cmd"] == "loop" else None,
            # where `globe_play` starts the show's clip (owner 28 Nov, 0:08): the page's own word once it has the clip
            # (a clip too short = 0), else this machine's setting -- the robot starts the hall's sound from it
            "from_s": GLOBE.get("from_s", GLOBE_FROM_S)}


def _globe_word(cmd: str, arg: str = "") -> dict:
    """A word to the page that is up (no new window -- black to the hand picture without a browser start between). The
    page answers within ~100 ms; until then it is 'loading' (the robot waits for the answer, not for an old one)."""
    _next_word(cmd, arg)
    if GLOBE["report"] not in ("loading", "error"):
        GLOBE.update(report="loading", report_at=time.monotonic())
    if WINDOWS:
        import threading

        threading.Thread(target=_bring_to_front, args=(0,), kwargs={"title": GLOBE_TITLE, "wait_s": 2.0},
                         name="globe-front-word", daemon=True).start()
    return {"ok": True, "opened": "globe", "kept": True, **_globe_report()}


def globe_ready(display: str = "") -> dict:
    """The globe's window up, the clip in memory, paused on its first frame. A page that is up and fine (asking, not in
    error) is told to show it -- no new browser; otherwise a new window replaces whatever is there."""
    return _globe_open(display, dark=False)


def globe_black(display: str = "") -> dict:
    """The globe black, the clip loaded behind it (owner 26 Nov ~15:10 "บางทีตอนยังไม่โชว์จะให้มันจอดำไว้"): `globe_ready`
    shows its first frame, `globe_play` plays it -- both without a new window."""
    return _globe_open(display, dark=True)


def globe_loop(name: str, display: str = "") -> dict:
    """One of this machine's loop clips on the globe, round and round, silent (owner 26 Nov ~21:10 "ตอนโชว์เสร็จอาจจะเปิด
    คลิปพวกนี้รันระหว่างนั้นยาวๆ"): a word to the page that is up, else its window opened on it. The show's clip stays in the
    page's memory -- `globe_ready` / `globe_black` / `globe_play` take the player back. `name` = an id `globe_status` lists,
    or GLOBE_LOOP_ALL: every one of them in turn (owner 28 Nov)."""
    name = str(name or "").strip()
    loops = _globe_loops()
    if name == GLOBE_LOOP_ALL:
        if not loops:
            return {"ok": False, "error": "no such loop", "loops": []}
        return _globe_open(display, dark=False, loop=name)
    if name not in loops:
        return {"ok": False, "error": "no such loop", "loops": sorted(loops)}
    return _globe_open(display, dark=False, loop=name)


def _globe_open(display: str, *, dark: bool, loop: str = "") -> dict:
    name = "globe_loop" if loop else "globe_black" if dark else "globe_ready"
    if not WINDOWS:
        return _unsupported(name)
    mode = "loop" if loop else "black" if dark else "ready"
    import subprocess
    import threading

    with _GLOBE_LOCK:                        # one open at a time, whoever asks (the robot's /do, the staff page)
        # (review 28 Nov: a window opened before v11 survives the upgrade -- install.cmd stops python, not the kiosk -- and
        # its old page drops `*` while the cards say the round is on. `*` is a word only to a page that said it can do it;
        # to an older page it is a new window.)
        too_old = loop == GLOBE_LOOP_ALL and not GLOBE.get("page_all")
        if (_globe_alive() and GLOBE["report"] not in (None, "error") and (loop or _globe_file() is not None)
                and not too_old):
            return _globe_word("loop" if loop else "black" if dark else "show", loop)
        clip = _globe_file()
        if clip is None and not loop:
            return {"ok": False, "error": "no globe clip on this machine",
                    "instruction": "เครื่องนี้ไม่มีไฟล์คลิปลูกโลก (ROOM_AGENT_GLOBE_CLIP) ให้บอกตรงๆ"}
        if _globe_starting() and GLOBE["launch_mode"] == mode and GLOBE["launch_arg"] == loop:
            # that window, on its way up (GLOBE_START_S): kept -- another launch would kill it first
            return {"ok": True, "opened": "globe", "kept": True, "starting": True, **_globe_report()}
        browser = _emma_browser()
        if not browser:
            return {"ok": False, "error": "no Chrome or Edge on this machine"}
        screen = _pick_display(display)
        if screen is None:
            return {"ok": False, "error": "no such display", "displays": [d["device"] for d in displays()]}

        _emma_windows(close=True, profile=GLOBE_PROFILE)
        seq = _next_word(mode, loop, report=None, report_at=0.0, polled_at=0.0, launch_at=time.monotonic())
        GLOBE.update(launch_seq=seq, launch_mode=mode, launch_arg=loop)
        GLOBE_PROFILE.mkdir(parents=True, exist_ok=True)
        _prepare_profile(GLOBE_PROFILE)
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            where = "--window-position=%d,%d" % (screen["x"] + screen["width"] // 4, screen["y"] + screen["height"] // 4)
            proc = subprocess.Popen([browser, "--user-data-dir=%s" % GLOBE_PROFILE, *_EMMA_FLAGS, *GLOBE_FLAGS, where,
                                     "http://127.0.0.1:%d/globe/page%s" % (PORT, "?loop=" + loop if loop
                                                                             else "?dark=1" if dark else "")],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags)
        except OSError as exc:
            GLOBE["launch_at"] = 0.0                 # nothing on its way up
            return {"ok": False, "error": "could not start the browser", "detail": str(exc)}
    threading.Thread(target=_bring_to_front, args=(proc.pid,),
                     kwargs={"display": screen, "title": GLOBE_TITLE, "wait_s": 20.0},
                     name="globe-front", daemon=True).start()
    try:
        monitor("on")
    except Exception:
        logger.exception("could not wake the display")
    _keep_display_on(True)
    return {"ok": True, "opened": "globe", "display": screen["device"], **_globe_report()}


def globe_play() -> dict:
    """Play the clip once from its start (the page takes the word within 100 ms). Its window not up / not loaded: said
    in `page` (the caller decides to wait for `loaded` first -- app/globe_clip.py on the robot). The window is put on top
    again first: anything opened over it since stays under the globe's picture."""
    _next_word("play")
    if WINDOWS:
        import threading

        threading.Thread(target=_bring_to_front, args=(0,), kwargs={"title": GLOBE_TITLE, "wait_s": 2.0},
                         name="globe-front-play", daemon=True).start()
    return {"ok": True, "played": "globe", **_globe_report()}


def globe_stop() -> dict:
    _next_word("stop")
    return {"ok": True, "stopped": "globe", **_globe_report()}


def globe_close() -> dict:
    if not WINDOWS:
        return _unsupported("globe_close")
    with _GLOBE_LOCK:                        # (not in the middle of another's open)
        closed = _emma_windows(close=True, profile=GLOBE_PROFILE)
        _next_word("idle", "", report=None, report_at=0.0, polled_at=0.0, launch_at=0.0)
    if not _emma_windows(close=False):          # the Emma screen's window keeps the display awake if it is up
        _keep_display_on(False)
    return {"ok": True, "closed": "globe" if closed else "nothing_open"}


def globe_status() -> dict:
    return {"ok": True, **_globe_report()}


# ==================== the globe's staff page (owner 27 Nov) ====================
# "อยากให้ทำลิ้งสำหรับคุมลูกโลกแยกหน่อย เพราะจะให้คนอื่นสามารถกดได้ กดเปลี่ยนคลิปลูกโลก กรณีหุ่นปิดหรือไม่ได้เชื่อม". Until now the robot's
# card 4 (its /do, x-room-token) was the only way to the globe from afar: the robot off or off the Wi-Fi = only this laptop's
# own keyboard. `/globe/control` is a page of THIS agent for staff phones on the venue's Wi-Fi -- no robot in between.
# * Its own key, ROOM_AGENT_CONTROL_KEY -- never the robot's ROOM_AGENT_TOKEN, which must never reach a phone (that token
#   opens the whole catalogue /do serves). No key, or one shorter than CONTROL_KEY_MIN, = the page does not exist (404).
# * `?key=` once sets an HttpOnly, SameSite=Strict cookie scoped to /globe/control (a value derived from the key, never the
#   key) and moves on to the clean address by a tiny page of its own -- NOT a 303: a link opened from a QR code or a chat app
#   is a cross-site navigation, and a Strict cookie set on a redirect inside it is not sent (24 Nov, the robot's staff page
#   from the owner's QR: "ขึ้นให้ใส่คีย์"). A new key in .env = every phone signed out.
# * Wrong keys: KEY_TRIES per KEY_WINDOW_S from one address (KEY_TRIES_ALL from all of them), then 429 -- the right key too,
#   until the window passes (a limit the right guess walks through limits nothing). A signed-in phone is not affected.
# * A press is a POST with the cookie, same-origin (Sec-Fetch-Site / Origin against Host) and a JSON body (another site's
#   "simple" POST cannot send one without a preflight nobody answers).
# * Only the globe: `STAFF_ACTIONS` names -> the same `run_action` the robot's /do runs, so the room's ALLOW still decides
#   and every button is the robot's own function. Nothing from the request is ever looked up in the catalogue.
# * The robot's card 4 reads `globe_status` -- this same GLOBE -- so it shows what staff did, and its next press works as
#   before. The last word wins, whoever said it; this page says whose it was.
# * The globe's MUSIC is the hall screen's, started by the robot's card 4 (app/globe_clip.py `_sound`): from here "play" is
#   the picture alone, silent, and "stop" stops the picture only. The page says so.

CONTROL_KEY = os.getenv("ROOM_AGENT_CONTROL_KEY", "").strip()
#: A key shorter than this is a key somebody typed to try it -- the page stays off (the boot line says so).
CONTROL_KEY_MIN = 16
CONTROL_PATH = "/globe/control"
CONTROL_COOKIE = "emma_globe"
CONTROL_COOKIE_DAYS = 30
#: Wrong keys allowed per address (and from every address together) in the window before every key try is refused.
KEY_TRIES = 5
KEY_TRIES_ALL = 30
KEY_WINDOW_S = 60.0
#: address -> monotonic times of its wrong keys in the window; "*" = every address's.
_KEY_FAILS: dict[str, list[float]] = {}
#: How long "play" waits for a window it had to open to say "loaded" (the clip read from this disk into memory).
STAFF_LOAD_WAIT_S = 15.0
STAFF_LOAD_POLL_S = 0.2
#: The page's buttons -> the catalogue names they run. The whole of the staff page's reach.
STAFF_ACTIONS = {"ready": "globe_ready", "black": "globe_black", "play": "globe_play", "stop": "globe_stop",
                 "loop": "globe_loop", "close": "globe_close"}
#: `busy`: a press of this page going on (whose word the globe is on is GLOBE["by"]).
_STAFF: dict = {"busy": False}
#: The loop clips' names, as app/globe_clip.py's LOOP_TH says them on the robot's card 4 (a test keeps the two the same;
#: this module never imports app.config). An id not here shows as itself.
GLOBE_LOOP_TH = {"robot_head": "หน้าหุ่น Emma", "stars": "ดวงดาว",
                 "robot_head_cute": "หน้าหุ่น Emma", "stars_logo_spin": "ดวงดาว + โลโก้", "emma_tour": "ทัวร์ Emma",
                 "mission_embassy_world": "Mission Embassy World", "logo_inside": "โลโก้",
                 "fireworks_globe": "พลุ + ลูกโลก"}
_STAFF_ERRORS_TH = {
    "not enabled here": "เครื่องนี้ยังไม่ได้เปิดคำสั่งนี้ (ROOM_AGENT_ALLOW ใน .env)",
    "not supported on this machine": "เครื่องนี้เปิดหน้าคลิปไม่ได้ (ไม่ใช่ Windows)",
    "no globe clip on this machine": "เครื่องนี้ไม่มีไฟล์คลิปโชว์ (ROOM_AGENT_GLOBE_CLIP)",
    "no such loop": "ไม่มีคลิปวนนี้ในเครื่องแล้ว — รีเฟรชหน้านี้แล้วเลือกใหม่",
    "no Chrome or Edge on this machine": "เครื่องนี้ไม่มี Chrome หรือ Edge",
    "no such display": "ไม่เจอจอของลูกโลก — เช็คสายจอที่โน้ตบุ๊ก",
    "could not start the browser": "เปิดเบราว์เซอร์ไม่ได้ — ลองอีกครั้ง หรือเปิดคลิปที่เครื่องเอง",
    "not loaded": "คลิปโหลดไม่ทัน — ยังไม่เล่น ลองกดอีกครั้ง",
    "page error": "หน้าคลิปเล่นไม่ได้ — กด \"เปิดคลิปค้างไว้\" แล้วลองใหม่ หรือเปิดคลิปที่เครื่องเอง",
    "busy": "คำสั่งก่อนหน้ายังทำอยู่ — รอสักครู่",
}
#: Answers whose address may hold the key (the landing, the sign-in / slow pages): no Referer to anywhere.
CONTROL_HEADERS = {"Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer",
                   "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                              "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                                              "base-uri 'none'; form-action 'none'"}
#: The page at its clean address and its answers: same-origin only (review 27 Nov: `no-referrer` here might make an
#: engine send `Origin: null` on the page's own POST -- refused as cross-site; the clean address holds nothing secret).
PAGE_HEADERS = {**CONTROL_HEADERS, "Referrer-Policy": "same-origin"}
_CONTROL_SHELL = ('<!doctype html><html lang="th"><head><meta charset="utf-8">'
                  '<meta name="viewport" content="width=device-width, initial-scale=1"><title>คุมลูกโลก</title>'
                  '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0f17;color:#f2f4f8;'
                  'font-family:-apple-system,"Sukhumvit Set","Thonburi","Leelawadee UI","Noto Sans Thai",system-ui,sans-serif;'
                  'padding:20px;box-sizing:border-box}main{max-width:560px}h1{font-size:24px;margin:0 0 .5em}'
                  'p{font-size:18px;line-height:1.5;color:#c9cfdb}</style></head><body><main>%s</main></body></html>')
#: No cookie (or a wrong key): how to sign in -- no key in it, nothing from the request in it.
GLOBE_CONTROL_SIGN_IN = _CONTROL_SHELL % (
    '<h1>ยังไม่ได้เข้าหน้าคุมลูกโลก</h1>'
    '<p>เปิดลิงก์ (หรือสแกน QR) จากไฟล์ "เปิดหน้าคุมลูกโลก.html" ที่ทีมงานมี หนึ่งครั้งบนเครื่องนี้ แล้วหน้านี้จะเปิดได้เอง</p>'
    '<p>ถ้าเคยเปิดได้แล้วกลับมาขึ้นหน้านี้ แปลว่า key ของโน้ตบุ๊กลูกโลกถูกเปลี่ยน — ขอลิงก์ใหม่</p>')
GLOBE_CONTROL_SLOW = _CONTROL_SHELL % (
    '<h1>ใส่ key ผิดหลายครั้ง</h1><p>รอ 1 นาที แล้วเปิดลิงก์จากไฟล์ "เปิดหน้าคุมลูกโลก.html" อีกครั้ง</p>')
#: The right key: the cookie is set on THIS answer, then the page moves on to the address with no key in it (a same-site
#: navigation, so the Strict cookie goes with it). Nothing from the request in it.
GLOBE_CONTROL_LANDING = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=%s">'
                         '<script>location.replace(%r)</script><a href="%s">เปิดหน้าคุมลูกโลก</a>'
                         % (CONTROL_PATH, CONTROL_PATH, CONTROL_PATH))
GLOBE_CONTROL_PAGE = """<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>คุมลูกโลก</title>
<style>
:root{--bg:#0b0f17;--card:#151b27;--line:#2c3547;--ink:#f2f4f8;--soft:#a9b2c3;--go:#3ddc97;--warn:#ffb020;--bad:#ff6b6b;
      --accent:#5aa9ff}
*{box-sizing:border-box}
html{overflow-x:hidden;-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font-size:17px;line-height:1.4;
     font-family:-apple-system,"Sukhumvit Set","Thonburi","Leelawadee UI","Noto Sans Thai",system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:16px 16px 40px}
h1{font-size:21px;margin:2px 0 12px}
h2{font-size:15px;color:var(--soft);margin:18px 0 8px;font-weight:600}
.status{background:var(--card);border:2px solid var(--line);border-radius:14px;padding:12px 14px}
.status.go{border-color:var(--go)}.status.why{border-color:var(--warn)}.status.bad{border-color:var(--bad)}
#now{font-size:20px;font-weight:700;overflow-wrap:anywhere}
#meta{color:var(--soft);font-size:14px;margin-top:6px;overflow-wrap:anywhere}
.note{background:#1d1708;border:1px solid #5a4410;color:#ffe2a6;border-radius:12px;padding:10px 12px;font-size:14px;
      margin-top:12px;overflow-wrap:anywhere}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
button{font:inherit;font-weight:700;min-height:56px;border-radius:12px;border:2px solid var(--line);background:var(--card);
       color:var(--ink);padding:8px 10px;line-height:1.25;overflow-wrap:anywhere;word-break:break-word;
       touch-action:manipulation;-webkit-tap-highlight-color:transparent}
button.wide{grid-column:1/-1}
button.play{border-color:var(--go);color:var(--go)}
button.stop{border-color:var(--bad);color:var(--bad)}
button.on{background:var(--accent);border-color:var(--accent);color:#08101c}
button.armed{background:var(--warn);border-color:var(--warn);color:#111}
button:disabled{opacity:.45}
#result{min-height:1.4em;margin-top:8px;font-size:15px;font-weight:600;overflow-wrap:anywhere}
#result.go{color:var(--go)}#result.bad{color:var(--bad)}
</style></head><body><main>
<h1>ลูกโลก LED · หน้าคุมทีมงาน</h1>
<div class="status" id="statusBox"><div id="now">กำลังเช็คโน้ตบุ๊กลูกโลก…</div><div id="meta"></div></div>
<div id="result" role="status"></div>
<div class="note" id="soundNote">เสียงเพลงของคลิปลูกโลกมาจากจอใหญ่ผ่านหุ่น — ปุ่ม "เล่นคลิปลูกโลก" ในหน้านี้เล่น<b>ภาพอย่างเดียว
ไม่มีเสียง</b> (ใช้ได้แม้หุ่นปิดหรือไม่ได้เชื่อม) · ต้องการภาพพร้อมเสียง ให้กดช่อง 4 ในหน้าการ์ดของหุ่น ·
ปุ่มในหน้านี้ไม่หยุดเสียงที่จอใหญ่ — ถ้าเพลงจากช่อง 4 ยังดังอยู่ หยุดเสียงที่หน้าการ์ดของหุ่น</div>
<h2>คลิปโชว์ (ภาพมือ)</h2>
<div class="grid">
<button type="button" id="b_ready" data-op="ready">เปิดคลิปค้างไว้</button>
<button type="button" id="b_black" data-op="black">จอดำ</button>
<button type="button" id="b_play" data-op="play" class="play wide">เล่นคลิปลูกโลก ▶ (ภาพ ไม่มีเสียง)</button>
<button type="button" id="b_stop" data-op="stop" class="stop wide">หยุด</button>
</div>
<h2>คลิปวน (ไม่มีเสียง)</h2>
<div class="grid" id="loops"></div>
<div id="noLoops" hidden>เครื่องนี้ไม่มีคลิปวน</div>
<h2>คืนจอ</h2>
<div class="grid"><button type="button" id="b_close" data-op="close" class="wide">ปิดหน้าคลิป (ลูกโลกกลับเป็นจอปกติของเครื่อง)</button></div>
</main>
<script>
// Two taps (like the robot's cards page): the first arms the button for ARM_MS, the second -- not sooner than ARM_MIN_MS, a
// double tap is one tap -- sends it. Always for play / a loop / stop / close; for black while the hand picture is up or
// playing, and for "เปิดคลิปค้างไว้" while it plays (both take the playing clip away).
var ARM_MS = 4000, ARM_MIN_MS = 400, POLL_MS = 1000, POLL_SLOW_MS = 3000;
var state = null, busy = null, armed = null, armedAt = 0, signedOutNow = false, failures = 0, loopKey = null, timer = null;
var NOW = {
  not_open: ['ยังไม่เปิดหน้าคลิป — ลูกโลกแสดงจอปกติของโน้ตบุ๊ก', 'why'],
  loading: ['กำลังโหลดคลิป…', 'go'],
  loaded: ['ขึ้นภาพมือค้างไว้แล้ว ✓ พร้อมเล่น', 'go'],
  black: ['จอดำ (คลิปโหลดรอไว้แล้ว)', ''],
  playing: ['กำลังเล่นคลิปลูกโลก ▶', 'go'],
  ended: ['เล่นจบแล้ว (ค้างภาพสุดท้าย)', ''],
  stopped: ['หยุดแล้ว (ค้างภาพแรก)', ''],
  error: ['หน้าคลิปเล่นไม่ได้ — กด "เปิดคลิปค้างไว้" อีกครั้ง หรือเปิดคลิปที่เครื่องเอง', 'bad']
};
var TEXT = {ready: 'เปิดคลิปค้างไว้', black: 'จอดำ', play: 'เล่นคลิปลูกโลก ▶ (ภาพ ไม่มีเสียง)', stop: 'หยุด',
            close: 'ปิดหน้าคลิป (ลูกโลกกลับเป็นจอปกติของเครื่อง)'};
var ARMED = {ready: 'แตะอีกครั้ง — กลับไปภาพมือ (คลิปที่เล่นอยู่หยุด)', black: 'แตะอีกครั้งเพื่อจอดำ',
             play: 'แตะอีกครั้งเพื่อเล่น', stop: 'แตะอีกครั้งเพื่อหยุด', close: 'แตะอีกครั้ง — ปิดหน้าคลิป'};
function $(id) { return document.getElementById(id); }
function label(id) {
  if (id === '*') return 'ทุกคลิป';
  var hit = ((state && state.loops) || []).filter(function (l) { return l.id === id; })[0];
  return hit ? hit.label : (id || '');
}
function twoTaps(op) {
  var page = state && state.page;
  if (op === 'play' || op === 'stop' || op === 'close' || op.indexOf('loop:') === 0) return true;
  if (op === 'black') return page === 'loaded' || page === 'playing';
  if (op === 'ready') return page === 'playing';
  return false;
}
function say(text, cls) { var r = $('result'); r.textContent = text; r.className = cls || ''; }
function signedOut() {
  signedOutNow = true; busy = null; armed = null;
  say('ยังไม่ได้เข้าสู่ระบบ หรือ key ของโน้ตบุ๊กลูกโลกเปลี่ยนแล้ว — เปิดลิงก์จากไฟล์ "เปิดหน้าคุมลูกโลก.html" อีกครั้ง', 'bad');
  render();
}
function press(op) {
  if (busy || signedOutNow) return;
  if (twoTaps(op)) {
    var since = Date.now() - armedAt;
    if (armed !== op || since > ARM_MS) {
      armed = op; armedAt = Date.now(); render();
      setTimeout(render, ARM_MS + 50);
      return;
    }
    if (since < ARM_MIN_MS) return;
  }
  armed = null;
  send(op);
}
function send(op) {
  busy = op; render(); say('กำลังส่งคำสั่ง…', '');
  var body = {op: op.split(':')[0]};
  if (op.indexOf('loop:') === 0) body.name = op.slice(5);
  fetch('/globe/control/do', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
                              cache: 'no-store', credentials: 'same-origin'}).then(function (r) {
    if (r.status === 403 || r.status === 404) { signedOut(); return null; }
    return r.json();
  }).then(function (j) {
    if (j) say(j.ok ? (j.done_th || 'ส่งคำสั่งแล้ว') : (j.error_th || 'ไม่สำเร็จ'), j.ok ? 'go' : 'bad');
  }).catch(function () {
    say('ติดต่อโน้ตบุ๊กลูกโลกไม่ได้ (Wi-Fi / เครื่องปิด / โปรแกรมไม่ได้รัน) — เปิดคลิปที่เครื่องเอง', 'bad');
  }).then(function () { busy = null; render(); poll(); });
}
function render() {
  var box = $('statusBox'), page = state && state.page;
  if (signedOutNow) {
    $('now').textContent = 'ยังไม่ได้เข้าสู่ระบบ'; box.className = 'status bad';
  } else if (failures && !state) {
    $('now').textContent = 'ติดต่อโน้ตบุ๊กลูกโลกไม่ได้ (Wi-Fi / เครื่องปิด / โปรแกรมไม่ได้รัน)'; box.className = 'status bad';
  } else if (state) {
    var line = page === 'looping' && state.loop === '*'
      ? ['กำลังวนทุกคลิปต่อกัน' + (state.loop_now ? ' — ตอนนี้: ' + label(state.loop_now) : '') + ' (ไม่มีเสียง)', 'go']
      : page === 'looping' ? ['กำลังวนคลิป "' + label(state.loop) + '" (ไม่มีเสียง)', 'go']
      : (NOW[page] || [page, '']);
    $('now').textContent = (failures ? 'ติดต่อไม่ได้ชั่วครู่ — ล่าสุด: ' : '') + line[0];
    box.className = 'status ' + (failures ? 'bad' : line[1]);
    var meta = [];
    meta.push(state.clip ? 'คลิปโชว์: ' + (state.clip_name || '') : 'เครื่องนี้ไม่มีไฟล์คลิปโชว์');
    if (state.last_by) meta.push('คำสั่งล่าสุดจาก: ' + (state.last_by === 'staff' ? 'หน้าคุมทีมงาน' : 'หุ่น (การ์ด 4)'));
    $('meta').textContent = meta.join(' · ');
  }
  ['ready', 'black', 'play', 'stop', 'close'].forEach(function (op) {
    var b = $('b_' + op), on = armed === op && Date.now() - armedAt < ARM_MS;
    b.disabled = !!busy || signedOutNow || !state || ((op === 'ready' || op === 'black' || op === 'play') && !state.clip);
    b.classList.toggle('armed', on);
    b.textContent = busy === op ? 'กำลังส่ง…' : on ? ARMED[op] : TEXT[op];
  });
  var loops = (state && state.loops) || [], row = $('loops');
  // "วนทุกคลิป" (owner 28 Nov): first, across the row -- every clip below in turn, each once (two or more clips)
  if (state && state.all) loops = [{id: '*', label: label('*')}].concat(loops);
  var key = loops.map(function (l) { return l.id + '=' + l.label; }).join('|');
  if (key !== loopKey) {
    loopKey = key; row.textContent = '';
    loops.forEach(function (l) {
      var b = document.createElement('button');
      b.type = 'button'; b.dataset.loop = l.id;
      b.onclick = function () { press('loop:' + l.id); };
      row.appendChild(b);
    });
  }
  $('noLoops').hidden = !state || loops.length > 0;
  Array.prototype.forEach.call(row.children, function (b) {
    var id = b.dataset.loop, op = 'loop:' + id, going = !!(state && page === 'looping' && state.loop === id);
    var on = armed === op && Date.now() - armedAt < ARM_MS;
    b.disabled = !!busy || signedOutNow || going;
    b.className = (id === '*' ? 'wide ' : '') + (on ? 'armed' : going ? 'on' : '');
    b.textContent = id === '*' ? (busy === op ? 'กำลังเปิดวนทุกคลิป…' : on ? 'แตะอีกครั้ง — วนทุกคลิปต่อกัน'
      : going ? '✓ วนทุกคลิปอยู่' : 'วนทุกคลิป (ต่อกันทีละคลิป)')
      : busy === op ? 'กำลังเปิดคลิปวน…' : on ? 'แตะอีกครั้ง — วน ' + label(id)
      : going ? '✓ วนอยู่: ' + label(id) : label(id);
  });
}
function poll() {
  clearTimeout(timer);
  if (signedOutNow) return;
  if (document.hidden) { timer = setTimeout(poll, POLL_SLOW_MS); return; }
  fetch('/globe/control/state', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) {
    if (r.status === 403 || r.status === 404) { signedOut(); return null; }
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }).then(function (j) {
    if (!j) return;
    state = j; failures = 0; render();
    timer = setTimeout(poll, POLL_MS);
  }).catch(function () {
    failures++; render();
    timer = setTimeout(poll, failures > 3 ? POLL_SLOW_MS : POLL_MS);
  });
}
['ready', 'black', 'play', 'stop', 'close'].forEach(function (op) { $('b_' + op).onclick = function () { press(op); }; });
document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
render();
poll();
</script></body></html>"""


def _control_on() -> bool:
    return len(CONTROL_KEY) >= CONTROL_KEY_MIN


#: `key=<anything>` in a logged address (review 27 Nov: uvicorn's access log wrote "GET /globe/control?key=<the key>" into
#: agent.log on every sign-in -- the file people send around when something is wrong).
_KEY_IN_ADDRESS = re.compile(r"([?&]key=)[^&#\s\"]*", re.IGNORECASE)


class _HideKeys(logging.Filter):
    """The access log's address with any key= value blanked (ASCII: agent.log is a headless process's stdout)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and any(isinstance(a, str) and "key=" in a.lower() for a in record.args):
            record.args = tuple(_KEY_IN_ADDRESS.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str) and "key=" in record.msg.lower():
            record.msg = _KEY_IN_ADDRESS.sub(r"\1***", record.msg)
        return True


def _hide_keys_in_access_log() -> None:
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _HideKeys) for f in log.filters):
        log.addFilter(_HideKeys())


def _control_cookie() -> str:
    """The cookie's value: derived from the key (a new key signs every phone out), never the key itself."""
    return hmac.new(CONTROL_KEY.encode("utf-8"), b"emma-globe-control-v1", hashlib.sha256).hexdigest()


def _control_cookie_ok(request: Request) -> bool:
    value = request.cookies.get(CONTROL_COOKIE)
    return (_control_on() and isinstance(value, str) and bool(value)
            and hmac.compare_digest(value.encode("utf-8"), _control_cookie().encode("utf-8")))


def _control_key_ok(value: str) -> bool:
    return _control_on() and hmac.compare_digest(str(value).encode("utf-8"), CONTROL_KEY.encode("utf-8"))


def _key_blocked(client: str) -> bool:
    """Too many wrong keys from this address (or from all of them) in the last KEY_WINDOW_S."""
    now = time.monotonic()
    for who in list(_KEY_FAILS):
        kept = [t for t in _KEY_FAILS[who] if now - t < KEY_WINDOW_S]
        if kept:
            _KEY_FAILS[who] = kept
        else:
            del _KEY_FAILS[who]
    return len(_KEY_FAILS.get(client, ())) >= KEY_TRIES or len(_KEY_FAILS.get("*", ())) >= KEY_TRIES_ALL


def _key_failed(client: str) -> None:
    now = time.monotonic()
    for who in (client, "*"):
        _KEY_FAILS.setdefault(who, []).append(now)


def _same_origin(request: Request) -> bool:
    """A press from this agent's own page: Sec-Fetch-Site same-origin and/or Origin = this Host -- and at least one of the
    two said (every browser sends Origin on a POST). Another site's page, a sandboxed frame ('null'), a scripted client
    with neither = refused."""
    site = request.headers.get("sec-fetch-site")
    if site is not None and site != "same-origin":
        return False
    origin = request.headers.get("origin")
    if origin is not None:
        host = request.headers.get("host", "")
        if not host or origin not in ("http://" + host, "https://" + host):
            return False
    return site is not None or origin is not None


def staff_view() -> dict:
    """What the staff page shows: the globe now (the same report the robot's card 4 reads), the loop clips by name, and
    whose word the globe is on (this page's, or the robot's / the console's /do)."""
    st = _globe_report()
    return {"ok": True, "page": st["page"], "clip": st["clip"], "clip_name": st["clip_name"],
            "loops": [{"id": i, "label": GLOBE_LOOP_TH.get(i, i)} for i in st["loops"]],
            "loop": st["loop"], "last_by": GLOBE.get("by") if GLOBE["seq"] else None,
            # "วนทุกคลิป" (owner 28 Nov): its button with two clips or more, and the clip on now in a round
            "all": len(st["loops"]) > 1, "loop_now": st.get("loop_now")}


async def _staff_play() -> dict:
    """"Play" from the staff page: the picture alone (the music is the robot's, through the hall screen). A window that is
    up takes the word at once (still loading: the page plays it once it is in); none up (or one in error) = opened first,
    paused on the first frame, and waited for -- a word sent before the new page's first ask would be an OLD word to it,
    and never played (the page plays only words newer than itself). A window still starting (GLOBE_START_S, whoever
    opened it) is waited for, never launched again."""
    if not (_globe_alive() and GLOBE["report"] not in (None, "error")):
        if not _globe_starting():
            up = await run_action("globe_ready", {})
            if not up.get("ok"):
                return up
        began = time.monotonic()
        while True:
            await asyncio.sleep(STAFF_LOAD_POLL_S)
            # settled: the show's clip in (loaded / black) -- or a loop (a window started on one): the page takes the
            # show's clip back itself on the play word
            if _globe_alive() and GLOBE["report"] in ("loaded", "black", "looping", "ended", "stopped", "playing"):
                break
            if _globe_alive() and GLOBE["report"] == "error":
                return {"ok": False, "error": "page error"}
            if time.monotonic() - began >= STAFF_LOAD_WAIT_S:
                return {"ok": False, "error": "not loaded"}
    return await run_action("globe_play", {})


def _staff_done_th(op: str, name: str, result: dict) -> str:
    if op == "ready":
        return "ขึ้นภาพมือค้างไว้แล้ว (ถ้าหน้าคลิปเพิ่งเปิด รอโหลดสักครู่)"
    if op == "black":
        return "จอดำแล้ว (คลิปโหลดรอไว้)"
    if op == "play":
        return "สั่งเล่นแล้ว — ภาพอย่างเดียว ไม่มีเสียง (เสียงมาจากช่อง 4 ของหุ่นเท่านั้น)"
    if op == "stop":
        return "หยุดแล้ว (ภาพ)" if result.get("page") != "not_open" else "หน้าคลิปไม่ได้เปิดอยู่ — ไม่มีอะไรให้หยุด"
    if op == "loop" and name == GLOBE_LOOP_ALL:
        return "วนทุกคลิปแล้ว — เล่นต่อกันทีละคลิป (ไม่มีเสียง)"
    if op == "loop":
        return "วนคลิป \"%s\" แล้ว (ไม่มีเสียง)" % GLOBE_LOOP_TH.get(name, name)
    return "ปิดหน้าคลิปแล้ว" if result.get("closed") == "globe" else "ไม่มีหน้าคลิปเปิดอยู่"


async def staff_press(op: str, name: str = "", client: str = "") -> dict:
    """One button of the staff page: the robot's own globe functions through `run_action`, nothing else."""
    action = STAFF_ACTIONS.get(op)
    if action is None:
        return {"ok": False, "error": "unknown", "error_th": "ปุ่มนี้ไม่มีในหน้าคุมลูกโลก"}
    if _STAFF["busy"]:
        return {"ok": False, "error": "busy", "error_th": _STAFF_ERRORS_TH["busy"]}
    _STAFF["busy"] = True
    mine = _COMMANDER.set("staff")                       # every word of this press is this page's (GLOBE["by"])
    try:
        if op == "play":
            result = await _staff_play()
        else:
            result = await run_action(action, {"name": name} if op == "loop" else {})
    finally:
        _COMMANDER.reset(mine)
        _STAFF["busy"] = False
    ok = bool(result.get("ok"))
    _record("staff:" + action, ok, str(result.get("opened") or result.get("closed") or result.get("error") or ""), client)
    if ok:
        return {"ok": True, "op": op, "done_th": _staff_done_th(op, name, result)}
    why = str(result.get("error") or "")
    return {"ok": False, "op": op, "error": why[:60],
            "error_th": _STAFF_ERRORS_TH.get(why, "ไม่สำเร็จ — ลองอีกครั้ง หรือเปิดคลิปที่โน้ตบุ๊กลูกโลกเอง")}


# ==================== the hall's films, kept on this machine (owner 27 Nov) ====================
# "เก็บวิดีโอไว้ในโน้ตบุ๊กจอใหญ่". The 27 Nov rehearsal: the hall page fetched the 150 MB tech film from the robot on every
# big-screen open, card 2 and reload (its /event-clip/<sha>, no-store) -- 783 MB in one hour over the robot's 2.4 GHz Wi-Fi,
# pings up to 3.5 s, Gemini calls and the lights failing, card 2's preload 6 min 46 s. Now the hall laptop keeps its own
# copy in ROOM_AGENT_HALL_FILMS (a folder: the room package's --hall-film, a file copied in by hand, or -- asked by the
# robot, HALL_FILMS_PULL on its side -- fetched from it ONCE) and the hall page on this machine plays it from here.
#
# * A film is known by its content's sha256, which is the robot's own pin of it (its address there is /event-clip/<sha>):
#   another cut is another hash and is never served for it. Hashed once per (file, mtime, size), by a scan of its own
#   (`_hall_scan`, every HALL_FILM_SCAN_S) and only once the file has stopped changing (HALL_FILM_STABLE_S) -- never in a
#   request: a film being copied in by hand must not hold up the one that is playing (review 27 Nov).
# * Served to THIS machine only, like the globe's routes -- but by the LAN address the robot reaches this agent on as well
#   as loopback: the hall page's origin is the robot (http://<robot>:<port>/mirror, a private address), and Chrome's Local
#   Network Access puts a request from a private origin to 127.0.0.1 behind a permission prompt nobody can answer on a
#   kiosk; private to private is not asked. A connection from this machine to its own LAN address arrives FROM that
#   address (`_own_machine`: the client is the socket's own address); every other machine on the LAN is refused.
# * The robot never names a path: it asks `hall_films` (what is held, by hash) and, to fill the store, `hall_film_fetch`
#   with the film's hash and its own address for it (one-time ticket) -- one download per hash at a time, resumed from
#   where a broken one stopped (`.<sha>.part`), checked against the hash before it is kept, never again once held.

HALL_FILMS = os.getenv("ROOM_AGENT_HALL_FILMS", "").strip()
HALL_FILM_TYPES = {".mp4": "video/mp4", ".webm": "video/webm"}

# ---- the event's backdrop: the hall's screen at rest loops it instead of the show's logo ----------------------------
# Owner 28 Nov ~19:15 (the clip "แนวนอน Final" on this laptop's desktop): "เวลาเราเปิดจอใหญ่ก็ให้เป็นคลิปนี้วนไปได้ไหม
# เอาแทนโลโก้เรา เพราะมันเป็น backdrop งานด้วย ส่วนของเราซีนเราก็เหมือนเดิมไปก่อน" -> silent, and "ขึ้นโลโก้" brings it
# back. The OWNER's file on this machine, not the robot's pinned film: found by a name pattern on the desktop of the
# person logged on (this agent runs as them), the newest match. Served to this machine's own hall page only, like the
# films. ROOM_AGENT_HALL_BACKDROP = an fnmatch pattern of the file's name without its extension ("*นอน*Final*": the
# desktop label could be read either way) or a full path; empty = none (the logo, as before).
HALL_BACKDROP = os.getenv("ROOM_AGENT_HALL_BACKDROP", "").strip()
#: what the hall page can play (a .mov of H.264 plays in Chrome when it is called mp4)
HALL_BACKDROP_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm"}
#: a file changed this recently is still being written (an export, a copy in progress): not served yet
HALL_BACKDROP_STILL_S = 10.0
#: Windows' "only in the cloud" marks (OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS)
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000


def _desktops() -> list[Path]:
    home = Path.home()
    found = [home / "Desktop", *sorted(home.glob("OneDrive*/Desktop"))]
    public = os.environ.get("PUBLIC", "").strip()
    if public:
        found.append(Path(public) / "Desktop")
    return [d for d in found if d.is_dir()]


def _hall_backdrop() -> Path | None:
    """The backdrop file now (looked up at each ask: a file put on the desktop later counts). Never raises."""
    return _desktop_file(HALL_BACKDROP, HALL_BACKDROP_TYPES)


def _desktop_file(setting: str, types: dict) -> Path | None:
    """The owner's file a setting names (a full path, or a name pattern on the desktops -- the newest match), of one of
    `types`. The backdrop's lookup, shared with the music's (30 Nov). Never raises."""
    import fnmatch
    import unicodedata

    if not setting:
        return None
    try:
        given = Path(os.path.expandvars(setting))
        if given.is_absolute():
            return given if given.is_file() and given.suffix.lower() in types else None
        want = unicodedata.normalize("NFC", setting).casefold()
        best, best_at, now = None, 0.0, time.time()
        for folder in _desktops():
            for f in folder.iterdir():
                if not f.is_file() or f.suffix.lower() not in types:
                    continue
                if not fnmatch.fnmatchcase(unicodedata.normalize("NFC", f.stem).casefold(), want):
                    continue
                st = f.stat()
                # (review 28 Nov: not an export still being written; not a OneDrive file that is only in the cloud --
                # it would download over the venue's network while the hall plays it)
                if now - st.st_mtime < HALL_BACKDROP_STILL_S or (getattr(st, "st_file_attributes", 0) & _CLOUD_ONLY):
                    continue
                if best is None or st.st_mtime > best_at:
                    best, best_at = f, st.st_mtime
        return best
    except OSError:
        return None


def hall_backdrop_status() -> dict:
    """For /health: is a backdrop set, found, its kind and size -- never its path (the account's name is in it)."""
    return _file_status(HALL_BACKDROP, _hall_backdrop())


def _file_status(setting: str, f: Path | None) -> dict:
    try:
        size = f.stat().st_size if f is not None else 0
    except OSError:
        f, size = None, 0
    return {"set": bool(setting), "found": f is not None, "ext": f.suffix.lower() if f is not None else None,
            "mb": round(size / 1048576, 1) if f is not None else None}


# ---- the music under the logo (owner 30 Nov ~21:15: "ตอนเราเชื่อมจอเวลาเปิดโลโก้ให้เปิดเพลงในไฟล์นี้ด้วยได้ไหม
# C:\Users\Lenovo\Desktop\videoplayback (1).mp4 แล้วก็ให้มันหยุดตอน emma เริ่ม หรือเพิ่มปุ่มเปิดปิดเพลงมา") -----------------
# The OWNER's file on this machine, like the backdrop: ROOM_AGENT_HALL_MUSIC = a full path or a name pattern on the desktop.
# The hall page plays its sound only (a video's picture is never shown): an <audio> element takes a video file's sound
# track. Served to this machine's own hall page only; the robot says when (app/face_mirror.py `music`).
HALL_MUSIC = os.getenv("ROOM_AGENT_HALL_MUSIC", "").strip()
#: what the hall page's <audio> can play -- a video file's sound track included
HALL_MUSIC_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav",
                    ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac",
                    ".mp4": "audio/mp4", ".m4v": "audio/mp4", ".mov": "audio/mp4", ".webm": "audio/webm"}


def _hall_music() -> Path | None:
    """The music file now (looked up at each ask). Never raises."""
    return _desktop_file(HALL_MUSIC, HALL_MUSIC_TYPES)


def hall_music_status() -> dict:
    """For /health: set / found / kind / size -- never its path."""
    return _file_status(HALL_MUSIC, _hall_music())


# ---- the big screen's clips at rest (owner 1 Dec ~09:55: "อยากเพิ่มจอใหญ่ให้สามารถวิดีโอได้ ... วิดีโอสตอรี่ ... และก็อีกคลิป
# โดยเพิ่มช่องกดเป็นหลายอันกับวน แต่เพลงก็ใช้เพลงเดิม" -> Embassy World Story, แนวนอน Final, Embassy Life animetion; each
# looped or all in turn) ----------------------------------------------------------------------------------------------------
# The OWNER's files on this machine, served to its own hall page only (muted there -- the logo's music plays on).
# ROOM_AGENT_HALL_CLIPS = "Label=where;Label=where" in button order -- `where` a full path, a path inside this agent's
# folder ("data/hall-films/embassy_world_story.mp4"), or a name on the desktop (no extension; the newest match).
# ROOM_AGENT_HALL_CLIPS_DIR = a folder (on the desktop unless a full path), made if missing: every video put in it is one
# more button after those, its name the label -- a new clip without a new package. The robot sees labels and ids, never
# a path (they carry the account's name).
HALL_CLIPS = os.getenv("ROOM_AGENT_HALL_CLIPS", "").strip()
HALL_CLIPS_DIR = os.getenv("ROOM_AGENT_HALL_CLIPS_DIR", "").strip()
#: what the hall page's <video> plays (the backdrop's kinds)
HALL_CLIP_TYPES = HALL_BACKDROP_TYPES
#: A list longer than this is cut (buttons on a phone).
HALL_CLIPS_MAX = 12


def _clip_id(label: str) -> str:
    return hashlib.sha1(("hall-clip:" + label).encode("utf-8")).hexdigest()[:12]


def _clips_folder() -> Path | None:
    if not HALL_CLIPS_DIR:
        return None
    given = Path(os.path.expandvars(HALL_CLIPS_DIR))
    if given.is_absolute():
        return given
    desks = _desktops()
    return (desks[0] if desks else Path.home() / "Desktop") / HALL_CLIPS_DIR


def _clip_where(where: str) -> Path | None:
    where = where.strip()
    if not where:
        return None
    given = Path(os.path.expandvars(where))
    if not given.is_absolute() and ("/" in where or "\\" in where):
        given = ROOT / where                              # (inside this agent's folder: the films it was installed with)
    if given.is_absolute():
        try:
            return given if given.is_file() and given.suffix.lower() in HALL_CLIP_TYPES else None
        except OSError:
            return None
    return _desktop_file(where, HALL_CLIP_TYPES)


def _hall_clips() -> list[tuple[str, str, Path | None]]:
    """[(id, label, file or None)] -- the configured ones in their order, then the folder's videos by name. Never raises."""
    out: list[tuple[str, str, Path | None]] = []
    seen: set[str] = set()
    for part in HALL_CLIPS.split(";"):
        if "=" not in part:
            continue
        label, where = part.split("=", 1)
        label = label.strip()[:60]
        if not label or label in seen:
            continue
        seen.add(label)
        out.append((_clip_id(label), label, _clip_where(where)))
    folder = _clips_folder()
    if folder is not None:
        now = time.time()

        def ready(f: Path) -> bool:
            # (the backdrop's guards -- review 1 Dec: not a big clip still being copied in, not a OneDrive file only in the
            # cloud that would stream over the venue's network)
            try:
                st = f.stat()
            except OSError:
                return False
            return (f.is_file() and f.suffix.lower() in HALL_CLIP_TYPES and now - st.st_mtime >= HALL_BACKDROP_STILL_S
                    and not (getattr(st, "st_file_attributes", 0) & _CLOUD_ONLY))
        try:
            files = sorted((f for f in folder.iterdir() if ready(f)), key=lambda f: f.name.casefold())
        except OSError:
            files = []
        for f in files:
            label = f.stem[:60]
            if label in seen:
                continue
            seen.add(label)
            out.append((_clip_id(label), label, f))
    return out[:HALL_CLIPS_MAX]


def hall_clips() -> dict:
    """The clips this machine can show at rest: {"ok", "clips": [{"id", "label", "found", "mb"}]} -- never a path."""
    clips = []
    for cid, label, f in _hall_clips():
        try:
            mb = round(f.stat().st_size / 1048576, 1) if f is not None else None
        except OSError:
            f, mb = None, None
        clips.append({"id": cid, "label": label, "found": f is not None, "mb": mb})
    return {"ok": True, "clips": clips}


def _hall_clip(cid: str) -> Path | None:
    return next((f for i, _label, f in _hall_clips() if i == cid), None)


def _hall_clips_folder_made() -> None:
    """The clips' folder on the desktop, made at the start when it is set and missing (a place to drop the next clip)."""
    folder = _clips_folder()
    if folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.warning("room agent: could not make the hall clips' folder")
#: Far above any film of the event (the tech film is ~150 MB): a fetch announcing more is refused before a byte is kept.
HALL_FILM_MAX_BYTES = 4 * 1024 ** 3
#: Disk left free after a fetch (a laptop that also records, shows, updates).
HALL_FILM_SPARE_BYTES = 1024 ** 3
#: One read of the robot's answer: the venue's Wi-Fi stalls for seconds, not for this long.
HALL_FILM_READ_TIMEOUT_S = 30.0
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TICKET = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
#: A file is hashed once the same (size, mtime) has been seen this long apart -- a copy still being written waits.
HALL_FILM_STABLE_S = 3.0
#: The store is looked at this often (the boot's first look, then one a few seconds later, hashes what was there).
HALL_FILM_SCAN_S = 5.0
#: `shas`: (path, mtime_ns, size) -> sha256 already worked out; `seen`: path -> ((path, mtime_ns, size), when first seen
#: so); `films`: sha256 -> (path, its key when hashed) -- what is served and said; `fetch`: sha -> the fetch's state
#: (fetching / done / failed, have, total, error); `scanned`: a look at the store has hashed every film in it since this
#: agent started -- until then `hall_films` says `scanning` (its list is not yet all it holds).
_HALL: dict = {"shas": {}, "seen": {}, "films": {}, "fetch": {}, "scanned": False}
_hall_index_lock = threading.Lock()
_hall_fetch_lock = threading.Lock()


def _hall_store() -> Path | None:
    if not HALL_FILMS:
        return None
    folder = Path(os.path.expandvars(HALL_FILMS))
    return folder if folder.is_absolute() else ROOT / folder


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hall_key(path: Path) -> tuple | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def _hall_scan() -> None:
    """One look at the store (its own thread, `_hall_scan_loop`; never a request's). *.mp4 / *.webm; a name starting
    with '.' is a fetch still going. A file is hashed once its (size, mtime) held HALL_FILM_STABLE_S since first seen, and
    kept only when it did not change while it was read. Scans wait for each other -- serving never waits for a scan."""
    folder = _hall_store()
    if folder is None or not folder.is_dir():
        _HALL["films"] = {}
        _HALL["scanned"] = True                          # (no store: it holds nothing, and that is the whole answer)
        return
    with _hall_index_lock:
        try:
            listing = sorted(folder.iterdir())
        except OSError:                                  # unreadable just now: what was held stays until next time
            return
        now = time.monotonic()
        shas, seen, films = {}, {}, {}
        pending = False                                  # a film here this look did not hash (yet)
        for path in listing:
            if path.name.startswith(".") or path.suffix.lower() not in HALL_FILM_TYPES or not path.is_file():
                continue
            key = _hall_key(path)
            if key is None:
                continue
            sha = _HALL["shas"].get(key)
            if sha is None:
                first = _HALL["seen"].get(str(path))
                if first is None or first[0] != key:
                    seen[str(path)] = (key, now)         # new, or still changing: looked at again next time
                    if HALL_FILM_STABLE_S > 0:
                        pending = True
                        continue
                elif now - first[1] < HALL_FILM_STABLE_S:
                    seen[str(path)] = first
                    pending = True
                    continue
                try:
                    sha = _sha256_file(path)
                except OSError:
                    pending = True
                    continue                             # locked (being copied in): next time
                if _hall_key(path) != key:
                    pending = True
                    continue                             # it changed while it was read: not this hash
            shas[key] = sha
            films.setdefault(sha, (path, key))
        _HALL.update(shas=shas, seen=seen, films=films)
        if not pending:
            _HALL["scanned"] = True                      # every film of the store hashed once: the list is the store


def _hall_scan_loop() -> None:
    while True:
        try:
            _hall_scan()
        except Exception:                                # noqa: BLE001 -- the next look
            logger.exception("hall films: looking at the store")
        time.sleep(HALL_FILM_SCAN_S)


def _hall_film(sha: str) -> Path | None:
    """The film with this hash, its file unchanged since it was hashed -- one stat, never a hash, never a lock."""
    found = _HALL["films"].get(sha)
    if found is None:
        return None
    path, key = found
    return path if _hall_key(path) == key else None


def _hall_held() -> dict[str, Path]:
    return {sha: path for sha in list(_HALL["films"]) if (path := _hall_film(sha)) is not None}


def hall_films() -> dict:
    """What this machine holds, by hash, and any fetch going -- the robot asks before it names this copy to the hall page.
    From the last scan: no hashing here. `scanning`: this agent has not hashed all of its store yet since it started (the
    boot's first look only notes a film; it is hashed a few seconds later) -- the list may be short, so the robot keeps
    what it was told before (app/hall_films.py; review 27 Nov: a reboot's "none" cost a 150 MB download)."""
    folder = _hall_store()
    if folder is None:
        return {"ok": False, "error": "no hall film store on this machine",
                "instruction": "เครื่องนี้ไม่ได้ตั้งที่เก็บหนัง (ROOM_AGENT_HALL_FILMS)"}
    films = []
    for sha, path in sorted(_hall_held().items()):
        try:
            films.append({"sha": sha, "bytes": path.stat().st_size})
        except OSError:
            continue
    with _hall_fetch_lock:
        going = [{"sha": sha, "state": f["state"], "have": f["have"], "total": f["total"], "error": f["error"]}
                 for sha, f in sorted(_HALL["fetch"].items())]
    out = {"ok": True, "films": films, "fetching": going}
    if not _HALL.get("scanned"):
        out["scanning"] = True
    return out


def _fetch_url_ok(url: str, sha: str) -> bool:
    """Only the robot's address of THAT film with its one-time ticket: http(s), a host, /event-clip/<sha>, `ticket` and
    nothing else, no credentials, no fragment."""
    from urllib.parse import parse_qs, urlparse

    try:
        p = urlparse((url or "").strip())
        p.port                                           # raises on a malformed port
    except ValueError:
        return False
    query = parse_qs(p.query, keep_blank_values=True)
    return (p.scheme in ("http", "https") and bool(p.hostname) and p.path == "/event-clip/" + sha
            and p.username is None and p.password is None and not p.fragment and set(query) == {"ticket"}
            and len(query["ticket"]) == 1 and bool(_TICKET.match(query["ticket"][0])))


def hall_film_fetch(sha: str, url: str, type: str = "mp4") -> dict:  # noqa: A002 -- the wire's own name
    """The robot's copy of one film into the store, ONCE, in the background: held already = nothing; a fetch of it going =
    that one (never two at once); otherwise one starts, from where a broken one stopped. The answer comes back now."""
    sha = str(sha or "").strip().lower()
    if not _SHA256.match(sha):
        return {"ok": False, "error": "bad sha"}
    folder = _hall_store()
    if folder is None:
        return {"ok": False, "error": "no hall film store on this machine",
                "instruction": "เครื่องนี้ไม่ได้ตั้งที่เก็บหนัง (ROOM_AGENT_HALL_FILMS)"}
    if not _fetch_url_ok(url, sha):
        return {"ok": False, "error": "not the robot's address of that film"}
    ext = "." + str(type or "mp4").strip().lower()
    if ext not in HALL_FILM_TYPES:
        return {"ok": False, "error": "not a film type"}
    if _hall_film(sha) is not None:
        return {"ok": True, "held": True}
    with _hall_fetch_lock:
        now = _HALL["fetch"].get(sha)
        if now is not None and now["state"] == "fetching":
            return {"ok": True, "fetching": True, "have": now["have"], "total": now["total"]}
        state = _HALL["fetch"][sha] = {"state": "fetching", "have": 0, "total": None, "error": None}
    threading.Thread(target=_hall_pull, args=(sha, url.strip(), ext, folder, state),
                     name="hall-film-" + sha[:8], daemon=True).start()
    return {"ok": True, "fetching": True, "started": True}


class _PullFailed(Exception):
    pass


def _hall_pull(sha: str, url: str, ext: str, folder: Path, state: dict) -> None:
    """One fetch (its own thread). A broken one keeps its `.part` for the next ask; a wrong one keeps nothing."""
    import urllib.error
    import urllib.request

    part = folder / (".%s.part" % sha)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        have = part.stat().st_size if part.is_file() else 0
        request = urllib.request.Request(url, headers={"Range": "bytes=%d-" % have} if have else {})
        try:
            response = urllib.request.urlopen(request, timeout=HALL_FILM_READ_TIMEOUT_S)  # noqa: S310 -- checked above
        except urllib.error.HTTPError as exc:
            if exc.code != 416 or not have:              # 416 on a resume: the part is already whole
                raise _PullFailed("http %d" % exc.code) from None
            response = None
        if response is not None:
            with response:
                if response.status == 206:
                    rng = re.match(r"bytes (\d+)-\d+/(\d+)$", response.headers.get("Content-Range") or "")
                    if not rng or int(rng.group(1)) != have:
                        raise _PullFailed("bad range")
                    total, mode = int(rng.group(2)), "ab"
                elif response.status == 200:
                    have, mode = 0, "wb"                 # no resume offered: from the start
                    total = int(response.headers.get("Content-Length") or 0) or None
                else:
                    raise _PullFailed("http %d" % response.status)
                if total is not None and total > HALL_FILM_MAX_BYTES:
                    raise _PullFailed("too big")
                if shutil.disk_usage(folder).free < max(0, (total or 0) - have) + HALL_FILM_SPARE_BYTES:
                    raise _PullFailed("disk full")
                with _hall_fetch_lock:
                    state.update(have=have, total=total)
                with part.open(mode) as out:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        have += len(chunk)
                        if have > HALL_FILM_MAX_BYTES:
                            raise _PullFailed("too big")
                        with _hall_fetch_lock:
                            state["have"] = have
                if total is not None and have != total:
                    raise _PullFailed("cut short")       # the part is kept: the next ask goes on from here
        if _sha256_file(part) != sha:
            part.unlink(missing_ok=True)                 # another cut / a broken resume: never kept, never served
            raise _PullFailed("sha mismatch")
        final = folder / (sha + ext)
        os.replace(part, final)
        key = _hall_key(final)
        if key is not None:                              # hashed just now: served at once, not hashed again
            with _hall_index_lock:                       # (a scan going on would otherwise drop it till the next)
                _HALL["shas"][key] = sha
                _HALL["films"] = {**_HALL["films"], sha: (final, key)}
        with _hall_fetch_lock:
            state.update(state="done", have=have, error=None)
        logger.info("hall film %s… kept (%d bytes)", sha[:12], have)
    except _PullFailed as exc:
        with _hall_fetch_lock:
            state.update(state="failed", error=str(exc))
        logger.warning("hall film %s… not fetched: %s", sha[:12], exc)
    except Exception as exc:                             # noqa: BLE001 -- off the Wi-Fi, a full disk, a locked file
        with _hall_fetch_lock:
            state.update(state="failed", error=type(exc).__name__)
        logger.warning("hall film %s… not fetched: %s", sha[:12], type(exc).__name__)


def _own_machine(request: Request) -> bool:
    """A request from this very machine: loopback, or its own LAN address (the client IS the socket's own address -- a
    connection to yourself). Every other machine on the LAN is refused."""
    import ipaddress

    def ip(raw) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        try:
            found = ipaddress.ip_address(str(raw or "").split("%")[0])
        except ValueError:
            return None
        return getattr(found, "ipv4_mapped", None) or found

    client = ip(request.client.host if request.client else "")
    if client is None:
        return False
    if client.is_loopback:
        return True
    server = ip((request.scope.get("server") or ("",))[0])
    return server is not None and client == server


def _local(request: Request) -> bool:
    """The globe's page is this machine's own: its routes answer nobody else (the agent listens on the LAN)."""
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost")


CAPABILITIES: dict[str, Capability] = {
    "list_windows": Capability(list_windows, risk="read", what="รายชื่อหน้าต่างที่เปิดอยู่"),
    "screenshot": Capability(screenshot, risk="read", what="เก็บภาพหน้าจอไว้ในเครื่องนั้น"),
    "screen": Capability(screen, risk="read", what="ภาพหน้าจอสดส่งกลับมาดูที่แผงคุม"),
    "open_program": Capability(_computer("open_program"), args=("name",), program_arg="name",
                               what="เปิดโปรแกรมในรายการของห้อง"),
    "close_program": Capability(_computer("close_program"), args=("name",), program_arg="name",
                                what="ปิดโปรแกรมในรายการของห้อง"),
    "open_in_browser": Capability(_computer("open_in_browser"), args=("url",),
                                  what="เปิดหน้าเว็บ (เฉพาะ http/https)"),
    "close_web_page": Capability(_computer("close_web_page"), what="ปิดหน้าเว็บที่เปิดไว้"),
    "emma_screen_open": Capability(emma_screen_open, args=("url",), optional=("display",),
                                   what="ขึ้นหน้าจอของหุ่นเต็มจอ (เฉพาะหน้า /mirror ของหุ่น)"),
    "emma_screen_close": Capability(emma_screen_close, what="เอาหน้าจอของหุ่นลง"),
    "emma_screen_volume": Capability(emma_screen_volume, optional=("step", "level"),
                                     what="เสียงของเครื่องนี้ทั้งเครื่อง (เสียงจอใหญ่): ขึ้น/ลงทีละขั้น หรือตั้ง 0-100"),
    "globe_ready": Capability(globe_ready, optional=("display",),
                              what="ขึ้นหน้าคลิปลูกโลกเต็มจอ ค้างภาพแรก (ไฟล์ในเครื่องนี้)"),
    "globe_black": Capability(globe_black, optional=("display",),
                              what="ลูกโลกจอดำ (คลิปโหลดรอไว้ข้างหลัง)"),
    "globe_play": Capability(globe_play, what="เล่นคลิปลูกโลกหนึ่งรอบ"),
    "globe_loop": Capability(globe_loop, args=("name",), optional=("display",),
                             what="ลูกโลกวนคลิป (เลือกจากคลิปวนในเครื่องนี้ ไม่มีเสียง)"),
    "globe_stop": Capability(globe_stop, what="หยุดคลิปลูกโลก"),
    "globe_close": Capability(globe_close, what="เอาหน้าคลิปลูกโลกลง"),
    "globe_status": Capability(globe_status, risk="read", what="คลิปลูกโลกโหลด/เล่น/จบแล้วหรือยัง"),
    "hall_films": Capability(hall_films, risk="read", what="หนังของงานที่เก็บไว้ในเครื่องนี้ (ตาม sha256)"),
    "hall_clips": Capability(hall_clips, risk="read", what="คลิปที่จอใหญ่เปิดได้ตอนพัก (ชื่อปุ่มกับรหัส ไม่มีที่อยู่ไฟล์)"),
    "hall_film_fetch": Capability(hall_film_fetch, args=("sha", "url"), optional=("type",),
                                  what="ดึงหนังของงานจากหุ่นมาเก็บในเครื่องนี้ครั้งเดียว (ตรวจ sha256)"),
    "media_control": Capability(_computer("media_control"), args=("action",), optional=("times",),
                                what="ปุ่มมีเดีย เล่น/หยุด/เสียง"),
    "press_key": Capability(press_key, args=("key",), what="กดปุ่มในรายการ เช่น เลื่อนสไลด์"),
    "focus_window": Capability(focus_window, args=("title",), what="ดึงหน้าต่างขึ้นมาข้างหน้า"),
    "lock_screen": Capability(lock_screen, what="ล็อกหน้าจอ"),
    "monitor": Capability(monitor, args=("state",), what="ปิด/เปิดจอ"),
    "reboot": Capability(reboot, what="รีสตาร์ทเครื่อง (กลับมาเอง)"),
    "shutdown": Capability(shutdown, what="ปิดเครื่อง (เปิดกลับต้อง WoL/กดเอง)"),
    "update": Capability(update, optional=("sha256",),
                         what="อัปเดตโค้ด agent จากเครื่องคุมแล้วรีสตาร์ต"),
    "type_text": Capability(type_text, args=("text",), risk="input", what="พิมพ์ข้อความ (คุมคีย์บอร์ดจริง)"),
    "mouse_click": Capability(mouse_click, args=("x", "y"), risk="input", what="คลิกเมาส์ (คุมเมาส์จริง)"),
}


def _record(action: str, ok: bool, detail: str = "", client: str = "") -> None:
    """One line per command, on the machine that ran it.

    Argument *names* are already in the capability's contract; their values are
    not written here. The same rule as the server's tool log, for the same
    reason — a log that quietly accumulates what people asked for is a box of
    personal data nobody decided to keep.
    """
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        line = {"at": datetime.now().isoformat(timespec="seconds"), "room": ROOM_NAME,
                "action": action, "ok": ok, "detail": detail, "from": client}
        path = LOG_DIR / (datetime.now().strftime("%Y-%m-%d") + ".jsonl")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:            # a log that cannot be written must not stop the hand
        logger.exception("could not write the room agent log")


async def run_action(action: str, args: dict[str, Any]) -> dict:
    """Execute one enabled capability on THIS machine."""
    name = (action or "").strip()
    cap = CAPABILITIES.get(name)
    if cap is None:
        return {"ok": False, "error": "unknown action", "known": sorted(CAPABILITIES)}
    # Enabled first: a capability this room did not turn on must not even
    # reveal whether its arguments were right.
    if name not in ALLOW and not (ALLOW & OPEN_LIST):
        return {"ok": False, "error": "not enabled here", "enabled": sorted(ALLOW),
                "instruction": "ห้องนี้ยังไม่ได้เปิดความสามารถนี้ ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}
    if cap.risk == "input" and not INPUT_ENABLED:
        return {"ok": False, "error": "input control is off",
                "instruction": "เครื่องนี้ปิดการคุมคีย์บอร์ด/เมาส์ไว้ ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}

    missing = [a for a in cap.args if not str(args.get(a, "")).strip()]
    if missing:
        return {"ok": False, "error": "missing argument", "missing": missing}

    if cap.program_arg:
        wanted = str(args.get(cap.program_arg, "")).strip().lower()
        if wanted not in PROGRAMS and not (PROGRAMS & OPEN_LIST):
            return {"ok": False, "error": "program not allowed here", "allowed": sorted(PROGRAMS),
                    "instruction": "ห้องนี้ยังไม่ได้อนุญาตโปรแกรมนี้ ให้บอกตรงๆ ห้ามบอกว่าเปิดแล้ว"}

    kwargs = {a: args[a] for a in cap.args}
    kwargs.update({a: args[a] for a in cap.optional if a in args})
    # Run the capability OFF the event loop and inside a guard. A blocking
    # ctypes call (monitor's window broadcast) must not freeze the agent for
    # every other request, and a raised exception must come back as JSON, not a
    # bare 500 the console (or Emma) cannot read — both seen 2026-09-25.
    try:
        if inspect.iscoroutinefunction(cap.run):
            result = await cap.run(**kwargs)
        else:
            result = await asyncio.to_thread(cap.run, **kwargs)
    except Exception as exc:
        logger.exception("action %r crashed on this machine", name)
        return {"ok": False, "error": "action failed on this machine",
                "detail": "%s: %s" % (type(exc).__name__, exc),
                "instruction": "คำสั่งนี้ทำงานผิดพลาดบนเครื่องนั้น ให้บอกตรงๆ ห้ามบอกว่าทำแล้ว"}
    return result if isinstance(result, dict) else {"ok": True, "result": result}


def create_app() -> FastAPI:
    app = FastAPI(title="Emma room agent", docs_url=None, redoc_url=None)

    @app.get("/health")
    async def health() -> dict:
        # The catalogue AND what is live. A server reading this can tell the
        # model what this room can actually do, instead of letting it promise
        # something and find out afterwards — and a person can tell "no agent
        # there" apart from "agent there, nothing enabled".
        backdrop = await asyncio.to_thread(hall_backdrop_status)   # (a look at the desktop: off the event loop)
        music = await asyncio.to_thread(hall_music_status)
        return {
            "ok": True,
            "room": ROOM_NAME,
            "armed": bool(ROOM_TOKEN),
            "enabled": sorted(CAPABILITIES) if (ALLOW & OPEN_LIST) else sorted(ALLOW & set(CAPABILITIES)),
            "everything_enabled": bool(ALLOW & OPEN_LIST),
            "any_program": bool(PROGRAMS & OPEN_LIST),
            "catalogue": {n: {"risk": c.risk, "what": c.what} for n, c in sorted(CAPABILITIES.items())},
            "programs": sorted(PROGRAMS),
            "input_control": INPUT_ENABLED,
            # Not a compatibility contract (the catalogue is that) -- just enough
            # for the console to see a self-update took: this changes when the
            # code does.
            "code_version": _code_version(),
            # The LAN MAC, so the console can fill rooms.json's "mac" for
            # Wake-on-LAN while this PC is on (it can't be read once it's off).
            "mac_hint": _mac_hint(),
            # Which screens this PC drives, so the robot's table can name the
            # big one ("display": "DISPLAY2") without anyone at this PC.
            "displays": [{k: v for k, v in d.items() if k != "hmon"} for d in _safe_displays()],
            # Emma's screen keeper (28 Nov): on / holding the room now / its last log lines (counts, no words)
            "own_room": own_room_status(),
            # the hall's backdrop at rest (28 Nov): set / found / kind / size -- never its path
            "hall_backdrop": backdrop,
            # the music under the logo (30 Nov): the same, never its path
            "hall_music": music,
        }

    @app.get("/globe/page")
    async def globe_page(request: Request):
        from fastapi.responses import HTMLResponse

        if not _local(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": "this machine's own page"})
        return HTMLResponse(GLOBE_PAGE, headers={"Cache-Control": "no-store"})

    @app.get("/globe/clip")
    async def globe_clip(request: Request):
        from fastapi.responses import FileResponse

        clip = _globe_file()
        if not _local(request) or clip is None:
            return JSONResponse(status_code=403 if clip is not None else 404, content={"ok": False})
        return FileResponse(clip, media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @app.get("/globe/loop/{name}")
    async def globe_loop_file(name: str, request: Request):
        """A loop clip of this machine, by its id (owner 26 Nov ~21:10) -- to this machine's own page only."""
        from fastapi.responses import FileResponse

        if not _local(request):
            return JSONResponse(status_code=403, content={"ok": False})
        clip = _globe_loops().get(name)
        if clip is None:
            return JSONResponse(status_code=404, content={"ok": False})
        return FileResponse(clip, media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @app.get("/globe/loops")
    async def globe_loops_list(request: Request) -> JSONResponse:
        """The loop clips' ids in order, for a round of all of them (GLOBE_LOOP_ALL) -- to this machine's own page only."""
        if not _local(request):
            return JSONResponse(status_code=403, content={"ok": False})
        return JSONResponse(content={"loops": sorted(_globe_loops())}, headers={"Cache-Control": "no-store"})

    @app.get("/hall-backdrop")
    async def hall_backdrop_file(request: Request):
        """The event's backdrop (HALL_BACKDROP), to this machine's own hall page only; 404 = none -- the page keeps the
        show's logo."""
        from fastapi.responses import FileResponse

        if not _own_machine(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": "this machine's own page"})
        path = await asyncio.to_thread(_hall_backdrop)
        if path is None:
            return JSONResponse(status_code=404, content={"ok": False})
        return FileResponse(path, media_type=HALL_BACKDROP_TYPES[path.suffix.lower()],
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/hall-clip/{cid}")
    async def hall_clip_file(cid: str, request: Request):
        """One of the clips at rest (HALL_CLIPS / HALL_CLIPS_DIR), by its id, to this machine's own hall page only."""
        from fastapi.responses import FileResponse

        if not _own_machine(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": "this machine's own page"})
        if not re.fullmatch(r"[0-9a-f]{12}", cid or ""):
            return JSONResponse(status_code=404, content={"ok": False})
        path = await asyncio.to_thread(_hall_clip, cid)
        if path is None:
            return JSONResponse(status_code=404, content={"ok": False})
        return FileResponse(path, media_type=HALL_CLIP_TYPES[path.suffix.lower()],
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/hall-music")
    async def hall_music_file(request: Request):
        """The music under the logo (HALL_MUSIC), to this machine's own hall page only; 404 = none -- the page plays
        nothing."""
        from fastapi.responses import FileResponse

        if not _own_machine(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": "this machine's own page"})
        path = await asyncio.to_thread(_hall_music)
        if path is None:
            return JSONResponse(status_code=404, content={"ok": False})
        return FileResponse(path, media_type=HALL_MUSIC_TYPES[path.suffix.lower()],
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/hall-film/{sha}")
    async def hall_film_file(sha: str, request: Request):
        """One of this machine's films, by its hash (the robot's pin), to this machine's own hall page only."""
        from fastapi.responses import FileResponse

        if not _own_machine(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": "this machine's own page"})
        if not _SHA256.match(sha):
            return JSONResponse(status_code=404, content={"ok": False})
        path = await asyncio.to_thread(_hall_film, sha)  # (a stat: never waits on a scan hashing another file)
        if path is None:
            return JSONResponse(status_code=404, content={"ok": False})
        return FileResponse(path, media_type=HALL_FILM_TYPES[path.suffix.lower()],
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/globe/cmd")
    async def globe_cmd(request: Request) -> JSONResponse:
        if not _local(request):
            return JSONResponse(status_code=403, content={"ok": False})
        now = dict(GLOBE)                                # (one snapshot: a word written meanwhile is the next ask's)
        GLOBE["polled_at"] = time.monotonic()            # the window is up (PAGE_GONE_S)
        return JSONResponse(content={"seq": now["seq"], "cmd": now["cmd"], "arg": now["arg"]},
                            headers={"Cache-Control": "no-store"})

    @app.post("/globe/report")
    async def globe_report(request: Request) -> JSONResponse:
        if not _local(request):
            return JSONResponse(status_code=403, content={"ok": False})
        try:
            body = await request.json()
        except Exception:
            body = {}
        state = str((body or {}).get("state") or "")[:16]
        if state in GLOBE_STATES:
            GLOBE.update(report=state, report_at=time.monotonic(), polled_at=time.monotonic())
            at = (body or {}).get("from")
            if isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= at <= 60:
                GLOBE["from_s"] = round(float(at), 2)    # (where the page will play the show's clip from: a short clip = 0)
            on = (body or {}).get("now")
            GLOBE["now"] = on if isinstance(on, str) and _LOOP_ID.match(on) else None   # (the loop clip on, owner 28 Nov)
            # this page can go round every clip (GLOBE_LOOP_ALL): a page opened before v11 says nothing (review 28 Nov)
            GLOBE["page_all"] = (body or {}).get("all") is True
        return JSONResponse(content={"ok": True})

    # ---- the globe's staff page (owner 27 Nov): the gates are written out at "the globe's staff page" above ----
    def _not_found() -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Not Found"})   # (what a route that does not exist says)

    @app.get(CONTROL_PATH)
    async def globe_control_page(request: Request):
        from fastapi.responses import HTMLResponse

        if not _control_on():
            return _not_found()
        client = request.client.host if request.client else ""
        key = request.query_params.get("key")
        if key is not None and _control_cookie_ok(request):
            # a phone already signed in, the QR scanned again: on to the clean address -- no key compared, nothing counted
            # (review 27 Nov: during a lockout it got "wrong key many times")
            return HTMLResponse(GLOBE_CONTROL_LANDING, headers=CONTROL_HEADERS)
        if key is not None:
            if _key_blocked(client):
                _record("staff:(sign in)", False, "too many wrong keys", client)
                return HTMLResponse(GLOBE_CONTROL_SLOW, status_code=429, headers=CONTROL_HEADERS)
            if not _control_key_ok(key):
                _key_failed(client)
                _record("staff:(sign in)", False, "bad key", client)
                return HTMLResponse(GLOBE_CONTROL_SIGN_IN, status_code=403, headers=CONTROL_HEADERS)
            response = HTMLResponse(GLOBE_CONTROL_LANDING, headers=CONTROL_HEADERS)
            response.set_cookie(CONTROL_COOKIE, _control_cookie(), max_age=CONTROL_COOKIE_DAYS * 24 * 3600,
                                path=CONTROL_PATH, httponly=True, samesite="strict")
            _record("staff:(sign in)", True, "", client)
            return response
        if not _control_cookie_ok(request):
            return HTMLResponse(GLOBE_CONTROL_SIGN_IN, status_code=403, headers=CONTROL_HEADERS)
        return HTMLResponse(GLOBE_CONTROL_PAGE, headers=PAGE_HEADERS)

    @app.get(CONTROL_PATH + "/state")
    async def globe_control_state(request: Request) -> JSONResponse:
        if not _control_on():
            return _not_found()
        if not _control_cookie_ok(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": "sign in"}, headers=CONTROL_HEADERS)
        # (off the loop: a stat / a folder listing must never hold up the kiosk's 100 ms asks)
        return JSONResponse(content=await asyncio.to_thread(staff_view), headers=PAGE_HEADERS)

    @app.post(CONTROL_PATH + "/do")
    async def globe_control_do(request: Request) -> JSONResponse:
        if not _control_on():
            return _not_found()
        client = request.client.host if request.client else ""
        if not _control_cookie_ok(request):
            _record("staff:(refused)", False, "no cookie", client)
            return JSONResponse(status_code=403, content={"ok": False, "error": "sign in"}, headers=CONTROL_HEADERS)
        if not _same_origin(request):
            _record("staff:(refused)", False, "cross site", client)
            return JSONResponse(status_code=403, content={"ok": False, "error": "cross_site"}, headers=CONTROL_HEADERS)
        if not request.headers.get("content-type", "").lower().startswith("application/json"):
            return JSONResponse(status_code=415, content={"ok": False, "error": "json only"}, headers=CONTROL_HEADERS)
        raw = await request.body()
        try:
            body = json.loads(raw) if len(raw) <= 1024 else None
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("op"), str) or not isinstance(body.get("name", ""), str):
            return JSONResponse(status_code=400, content={"ok": False, "error": "bad request"}, headers=CONTROL_HEADERS)
        result = await staff_press(body["op"].strip(), body.get("name", "").strip()[:40], client)
        return JSONResponse(status_code=200 if result.get("error") != "unknown" else 400, content=result,
                            headers=PAGE_HEADERS)

    @app.post("/do")
    async def do(request: Request) -> JSONResponse:
        client = request.client.host if request.client else ""
        if not ROOM_TOKEN:
            _record("(refused)", False, "no token configured", client)
            return JSONResponse(status_code=503, content={
                "ok": False, "error": "agent not armed",
                "instruction": "ROOM_AGENT_TOKEN is not set on this machine"})
        # (compared in constant time: the agent listens on the LAN -- review 27 Nov)
        if not hmac.compare_digest(request.headers.get("x-room-token", "").encode("utf-8"), ROOM_TOKEN.encode("utf-8")):
            _record("(refused)", False, "bad token", client)
            return JSONResponse(status_code=401, content={"ok": False, "error": "bad token"})
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(status_code=400, content={"ok": False, "error": "bad request"})
        action = str((body or {}).get("action", "")).strip()
        args = (body or {}).get("args") or {}
        if not isinstance(args, dict):
            return JSONResponse(status_code=400, content={"ok": False, "error": "bad args"})

        result = await run_action(action, args)
        ok = bool(result.get("ok"))
        # Only fields the action itself resolved from its own lists are copied
        # into the log — never the raw text that was asked for.
        detail = str(result.get("opened") or result.get("closed") or result.get("pressed")
                     or result.get("focused") or result.get("error") or "")
        _record(action or "(none)", ok, detail, client)
        return JSONResponse(content=result)

    return app


app = create_app()


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
    logger.info("room agent: room=%r", ROOM_NAME or "(unnamed)")
    if ALLOW & OPEN_LIST:
        logger.warning("EVERY capability in the catalogue is enabled here (%d of them).", len(CAPABILITIES))
    else:
        logger.info("room agent: enabled=%s", ",".join(sorted(ALLOW)) or "(none — every action will be refused)")
    if PROGRAMS & OPEN_LIST:
        logger.warning("ANY program the Start Menu can find may be started from the network.")
    else:
        logger.info("room agent: programs=%s", ",".join(sorted(PROGRAMS)) or "(none)")
    if not ROOM_TOKEN:
        logger.warning("ROOM_AGENT_TOKEN is not set — every command will be refused.")
    if INPUT_ENABLED:
        logger.warning("ROOM_AGENT_INPUT is on — this machine accepts typing and clicking from the network.")
    if HOST not in {"127.0.0.1", "localhost"}:
        logger.warning("listening on %s — keep it on the LAN and keep the token secret.", HOST)
    # the globe's staff page (owner 27 Nov): said at boot, never with its key
    if _control_on():
        logger.info("globe staff page: http://<this machine>:%d%s?key=… (ROOM_AGENT_CONTROL_KEY)%s", PORT, CONTROL_PATH,
                    "" if HOST not in {"127.0.0.1", "localhost"} else " -- this machine only (ROOM_AGENT_HOST)")
    elif CONTROL_KEY:
        logger.warning("ROOM_AGENT_CONTROL_KEY is shorter than %d characters — the globe's staff page stays off.",
                       CONTROL_KEY_MIN)
    if _own_room_putback_left():
        logger.info("room agent: putting back what the last Emma screen keeper left (volume, notifications, windows)")
    _hall_clips_folder_made()                        # (the hall clips' drop folder on the desktop, when it is set)
    if HALL_FILMS:
        # the store looked at from now on, off the requests: its films are hashed a few seconds after the boot
        logger.info("room agent: hall films kept in %s", _hall_store())
        threading.Thread(target=_hall_scan_loop, name="hall-films-scan", daemon=True).start()
    # Say at BOOT whether the delegated half of the catalogue can run here, for
    # the reason in `_computer`: those capabilities import late, so an
    # incomplete copy starts clean and the answer arrives in front of a customer.
    try:
        from app.tools import computer  # noqa: F401
    except Exception as exc:
        logger.error("NOT fully installed: %s", exc)
        logger.error("these will refuse until app/ and data/ are complete: %s",
                     ", ".join(n for n, c in sorted(CAPABILITIES.items())
                               if c.run.__qualname__.startswith("_computer")))
    # (uvicorn.run's own steps, with the key filter put on the access log AFTER the config set its logging up)
    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="info")
    _hide_keys_in_access_log()
    server = uvicorn.Server(config)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if not server.started:
        sys.exit(3)          # (uvicorn.run's own exit when it could not start -- run_room_agent.py reads a non-zero exit)


if __name__ == "__main__":
    main()
