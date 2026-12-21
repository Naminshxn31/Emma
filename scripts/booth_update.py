#!/usr/bin/env python3
"""
Update an unzipped emma-scan-booth kit from a small signed zip: the booth's code, nothing else.

    update-scan-booth.cmd                  # the newest emma-scan-booth-update*.zip in Downloads (or beside the kit)
    update-scan-booth.cmd <zip>            # that one (drop the zip on the .cmd)
    update-scan-booth.cmd undo             # the version before the last update back

Owner, 28 Nov 2026: "ทำไมต้อง copy ทุกครั้งที่แก้ไม่มีวิธีอื่นหรอ". Every fix to the booth on 27 Nov reached the booth PC
as the whole 447 MB kit, unzipped over the old folder by hand -- 458 MB of it Python and 267 MB the face model, neither
of which had changed; what had changed was ~6 MB of code. `pack_scan_booth.py --update` packs only that part
(`is_managed`) with `kit-version.json`; this applies it:

* **Never touches** what is the booth PC's own: `.env` (keys, the robot's address), `data/faces/booth/` (the guests,
  the queue for the robot, the photos), `data/booth-screen/` (the screen's sign-in and camera permission), `python/`
  and the face model. Not by a list of things to avoid -- by a list of the only places it writes (`MANAGED_*`); a
  manifest naming anything else is refused whole.
* **Signed** with a key derived from GUEST_SYNC_KEY (the booth already holds it; the zip does not): the link it is
  downloaded from is plain HTTP on the venue Wi-Fi, and what arrives is code this PC runs. A zip from anyone else, or
  changed on the way, is refused; so is one packed for a booth with another key.
* **Refuses, changing nothing**, when the new code needs what the booth does not have (`runtime_problems`: another
  Python, a package version, the model): that is the full kit again, by USB -- not a half-updated booth that dies at
  the first guest. Also while the booth is running (its window holds the old code), and a zip older than what is
  installed (`undo` is the way back).
* **Backs up** every file it replaces or removes first, in `.update-backup.new/`, which becomes `.update-backup/` only
  when the update is complete (review 28 Nov: building it over the last backup meant a failed update lost the way back
  from a bad one). A failure part-way puts the files back before it stops; an update cut off (window closed, power
  out) is finished or taken back by the next run before anything else (`recover`); `undo` puts the last one back.
* **update-scan-booth.cmd replaces itself**: everything after the updater in it is one parenthesized block that ends
  in `exit /b`, so cmd.exe never reads on from the new file at the old one's position.

**By itself, over the internet** (owner 8 Dec 2026: "อัพเดทผ่านไวไฟ จะได้ไม่ต้องลงไปที่ตู้หลายรอบ"): scripts/booth_run.py,
which start-scan-booth.cmd runs, asks the update site (`update_url`: tools/booth-update-site, published by
`pack_scan_booth.py --update --publish`) for its signed manifest every few minutes (`fetch_update`), downloads a newer
zip into `.update-inbox/` and checks it the same way as above, then applies it with `run` while no guest is at the
booth. The site wants a download token (`download_token`, derived from GUEST_SYNC_KEY like the signature, for another
purpose) but is trusted for nothing: the signature and the hashes are checked here, as for a zip from Downloads. `undo`
holds the version it took back (`HOLD`): it is not downloaded again; a newer one is.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import platform
import shutil
import socket
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

KIT_NAME = "emma-scan-booth"
MANIFEST = "kit-version.json"
BACKUP = ".update-backup"
#: The backup of an update in progress. It becomes BACKUP only once the update is complete: a failed update must not
#: cost the way back from the version before it (review 28 Nov: A -> B fine, B buggy, C fails part-way -> back at B
#: and `undo` said there was nothing to go back to).
PENDING = ".update-backup.new"
#: Nothing in a booth update is near this; a member bigger than it is a zip built to fill the memory, read before the
#: hash could say so.
MAX_MEMBER = 64 << 20
MAX_MANIFEST = 1 << 20
UPDATE_GLOB = "emma-scan-booth-update*.zip"
FORMAT = 1
BOOTH_PORT = 8771
SIGN_CONTEXT = b"emma-scan-booth update v1"
THAI = timezone(timedelta(hours=7))

#: The update site (tools/booth-update-site/worker.js on Cloudflare). BOOTH_UPDATE_URL in the booth's .env names
#: another; BOOTH_UPDATE_URL=off = no automatic update (the zip from Downloads still works).
UPDATE_URL = "https://emma-booth-update.embassy-mtk.workers.dev/"
#: The site's two files: the signed manifest (the update's kit-version.json) and the zip it describes.
REMOTE_MANIFEST = "latest.json"
REMOTE_ZIP = "emma-scan-booth-update.zip"
DOWNLOAD_CONTEXT = b"emma-scan-booth download v1"
#: Where booth_run.py puts a downloaded update (checked before it is kept there), beside the kit's own files.
INBOX = ".update-inbox"
#: Versions `undo` took back: never downloaded again (a newer version is).
HOLD = ".update-hold.json"
#: An update zip is ~6 MB; anything near this is not one.
MAX_ZIP = 64 << 20
_OFF = ("off", "0", "no", "false", "none")

#: The only places an update writes or removes (paths in the kit, "/" separated). Everything else in the kit belongs
#: to the booth PC: .env, python/, data/faces/booth/, data/faces/models/, data/booth-screen/, logs.
MANAGED_DIRS = ("app/", "scripts/", "client/", "data/registry/", "data/projects/", "data/policies/",
                "data/booth/frames/", "data/faces/voice/")
MANAGED_FILES = ("start-scan-booth.cmd", "check-scan-booth.cmd", "update-scan-booth.cmd", "อ่านก่อน.txt",
                 "certs/lan-cert.pem")
#: Names Windows opens as a device whatever the folder or extension ("app/nul.py" is NUL).
_DEVICES = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(1, 10)} | {"lpt%d" % i for i in range(1, 10)}
_MONTHS = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")


class Refused(Exception):
    """Nothing was changed; the message says why, in Thai, for whoever is at the booth."""


def _safe_parts(rel) -> bool:
    if not isinstance(rel, str) or not rel or "\\" in rel or ":" in rel or "\0" in rel or rel.startswith("/"):
        return False
    for part in rel.split("/"):
        # "", ".", "..": out of the folder. Trailing dots/spaces: Windows drops them ("app/x.py." is app/x.py).
        if part in ("", ".", "..") or part != part.strip() or part.endswith("."):
            return False
        if part.split(".")[0].lower() in _DEVICES:
            return False
    return True


def is_managed(rel) -> bool:
    """A path an update may write or remove. Case-blind, as Windows is ("APP/x.py" is app/x.py, ".ENV" is .env)."""
    if not _safe_parts(rel):
        return False
    low = rel.lower()
    return low in {f.lower() for f in MANAGED_FILES} or low.startswith(tuple(d.lower() for d in MANAGED_DIRS))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# --- signing (pack_scan_booth.py signs with the same functions) ------------------------------------------------------

def _sign_key(guest_key: str) -> bytes:
    # Derived, not GUEST_SYNC_KEY itself: the robot's sync key and this signature never check the same message.
    return hmac.new(guest_key.encode("utf-8"), SIGN_CONTEXT, hashlib.sha256).digest()


def _body(manifest: dict) -> bytes:
    return json.dumps({k: v for k, v in manifest.items() if k != "sig"}, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def sign(manifest: dict, guest_key: str) -> dict:
    if not guest_key:
        raise ValueError("no GUEST_SYNC_KEY to sign with")
    out = {k: v for k, v in manifest.items() if k != "sig"}
    out["sig"] = hmac.new(_sign_key(guest_key), _body(out), hashlib.sha256).hexdigest()
    return out


def verify(manifest: dict, guest_key: str) -> bool:
    sig = manifest.get("sig")
    if not guest_key or not isinstance(sig, str):
        return False
    return hmac.compare_digest(sig, hmac.new(_sign_key(guest_key), _body(manifest), hashlib.sha256).hexdigest())


def build_manifest(root: Path, *, built: str, commit: str, runtime: dict, guest_key: str) -> dict:
    """The signed manifest of the managed files under `root` (a staged update, or a whole kit)."""
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            if rel != MANIFEST and is_managed(rel):
                files[rel] = sha256_file(path)
    code = hashlib.sha256("".join("%s\0%s\n" % kv for kv in sorted(files.items())).encode("utf-8")).hexdigest()[:12]
    return sign({"kind": KIT_NAME, "format": FORMAT, "built": built, "commit": commit, "code": code,
                 "files": files, "runtime": runtime}, guest_key)


# --- reading -----------------------------------------------------------------------------------------------------

def _built(manifest: dict) -> datetime:
    return datetime.fromisoformat(manifest["built"])


def label(manifest: dict | None) -> str:
    if not manifest:
        return "ไม่ทราบรุ่น (ลงก่อนมีตัวอัปเดต)"
    try:
        t = _built(manifest).astimezone(THAI)
        when = "%d %s %d %02d:%02d" % (t.day, _MONTHS[t.month - 1], t.year, t.hour, t.minute)
    except (KeyError, ValueError, TypeError):
        when = "?"
    return "%s (%s)" % (when, manifest.get("code", "?"))


def _check_shape(m) -> dict:
    ok = (isinstance(m, dict) and m.get("kind") == KIT_NAME and m.get("format") == FORMAT
          and isinstance(m.get("files"), dict) and isinstance(m.get("runtime"), dict) and isinstance(m.get("sig"), str)
          and all(isinstance(k, str) and isinstance(v, str) and len(v) == 64 for k, v in m["files"].items()))
    if ok:
        try:
            _built(m)
        except (KeyError, ValueError, TypeError):
            ok = False
    if not ok:
        raise Refused("kit-version.json ในไฟล์นี้อ่านไม่ได้ — ไม่ใช่ชุดอัปเดตของตู้")
    return m


def read_manifest(z: zipfile.ZipFile, guest_key: str) -> dict:
    """The update's manifest, signature checked first, then every path it names."""
    name = "%s/%s" % (KIT_NAME, MANIFEST)
    try:
        info = z.getinfo(name)
    except KeyError:
        raise Refused("ไม่มี kit-version.json — ไม่ใช่ชุดอัปเดตแบบใหม่ (ชุดเต็ม หรือชุดอัปเดตก่อน 28 พ.ย.)") from None
    if info.file_size > MAX_MANIFEST:
        raise Refused("kit-version.json ในไฟล์นี้ใหญ่ผิดปกติ — ไม่ใช่ชุดอัปเดตของตู้")
    try:
        raw = z.read(info)
    except Exception:              # zlib.error, an "encrypted" flag (RuntimeError), a bad CRC: not an update to use
        raise Refused("kit-version.json ในไฟล์นี้เสีย — โหลดใหม่") from None
    try:
        m = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused("kit-version.json ในไฟล์นี้อ่านไม่ได้ — ไม่ใช่ชุดอัปเดตของตู้") from None
    return check_signed(m, guest_key)


def check_signed(m, guest_key: str) -> dict:
    """A manifest's shape, its signature with this booth's key, then every path it names: a zip's kit-version.json, or
    the update site's latest.json (the same manifest)."""
    _check_shape(m)
    if not verify(m, guest_key):
        raise Refused("ลายเซ็นไม่ตรงกับกุญแจของตู้นี้ (GUEST_SYNC_KEY ใน .env) — ไฟล์ถูกแก้ระหว่างทาง "
                      "หรือไม่ได้ทำให้ตู้นี้ ไม่ใช้")
    bad = [rel for rel in m["files"] if not is_managed(rel)]
    models = m["runtime"].get("models", {})
    if not isinstance(models, dict) or not isinstance(m["runtime"].get("packages", {}), dict):
        bad.append("runtime")
    else:
        bad += [rel for rel in models if not (_safe_parts(rel) and rel.lower().startswith("data/faces/models/"))]
    if bad:
        raise Refused("ชุดอัปเดตนี้จะเขียนนอกส่วนโปรแกรม (%s) — ไม่ใช้" % ", ".join(sorted(bad)[:5]))
    return m


def installed_manifest(kit: Path) -> dict | None:
    """What the kit says it is (written by the full kit or the last update). Not trusted for anything but which
    files the last update put there (so a file it no longer ships is removed) and its date."""
    path = kit / MANIFEST
    if not path.is_file():
        return None
    try:
        return _check_shape(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, ValueError, Refused):
        return None


def runtime_problems(kit: Path, runtime: dict) -> list[str]:
    """What the new code needs that THIS interpreter (the kit's own python) and the kit's model do not have."""
    out = []
    want = runtime.get("python")
    if want and want != platform.python_version():
        out.append("Python %s (ตู้มี %s)" % (want, platform.python_version()))
    for name, version in sorted(runtime.get("packages", {}).items()):
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            have = None
        if have != version:
            out.append("%s %s (ตู้มี %s)" % (name, version, have or "ไม่มี"))
    for rel, size in sorted(runtime.get("models", {}).items()):
        path = kit / rel
        if not path.is_file() or path.stat().st_size != size:
            out.append("โมเดล %s" % rel)
    return out


def env_value(kit: Path, name: str) -> str:
    """One setting of the kit's .env, read from the file (not this process's environment)."""
    env = kit / ".env"
    if not env.is_file():
        return ""
    try:
        from dotenv import dotenv_values
    except ImportError:                               # pragma: no cover -- the kit ships python-dotenv
        return ""
    return (dotenv_values(env).get(name) or "").strip()


def guest_key(kit: Path) -> str:
    return env_value(kit, "GUEST_SYNC_KEY")


def booth_running(port: int = BOOTH_PORT) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def downloads_dir() -> Path | None:
    """This user's Downloads folder (moved to OneDrive or another drive on some PCs: the shell's own setting first)."""
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                value, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
            path = Path(os.path.expandvars(value))
            if path.is_dir():
                return path
        except OSError:
            pass
    path = Path.home() / "Downloads"
    return path if path.is_dir() else None


def candidates(kit: Path) -> list[Path]:
    """emma-scan-booth-update*.zip ("... (1).zip" is a second download of it) beside the kit, in Downloads, and the one
    booth_run.py downloaded (`INBOX`)."""
    seen, out = set(), []
    for folder in (kit, kit.parent, downloads_dir(), kit / INBOX):
        if folder is None or not folder.is_dir():
            continue
        for path in folder.glob(UPDATE_GLOB):
            key = str(path.resolve()).lower()
            if path.is_file() and key not in seen:
                seen.add(key)
                out.append(path)
    return out


# --- changing the kit ------------------------------------------------------------------------------------------------

def plan(kit: Path, new: dict, old: dict | None) -> tuple[list[str], list[str]]:
    """(files to write, files to remove): new or changed ones, and the last update's files this one no longer ships."""
    writes = []
    for rel, digest in sorted(new["files"].items()):
        path = kit / rel
        if path.is_dir():
            raise Refused("%s เป็นโฟลเดอร์ในตู้นี้ ไม่ใช่ไฟล์ — ไม่เปลี่ยนอะไร" % rel)
        if not path.is_file() or sha256_file(path) != digest:
            writes.append(rel)
    shipped = {rel.lower() for rel in new["files"]}
    removes = sorted(rel for rel in (old or {}).get("files", {})
                     if is_managed(rel) and rel.lower() not in shipped and (kit / rel).is_file())
    return writes, removes


def _put(dst: Path, data: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".update-part")
    part.write_bytes(data)
    os.replace(part, dst)


def _member(z: zipfile.ZipFile, rel: str, digest: str) -> bytes:
    name = "%s/%s" % (KIT_NAME, rel)
    try:
        info = z.getinfo(name)
    except KeyError:
        raise Refused("ไฟล์ในชุดอัปเดตไม่ครบ (%s) — ไม่เปลี่ยนอะไร" % rel) from None
    if info.file_size > MAX_MEMBER:
        raise Refused("ไฟล์ในชุดอัปเดตใหญ่ผิดปกติ (%s) — ไม่เปลี่ยนอะไร" % rel)
    try:
        blob = z.read(info)
    except Exception:                                 # zlib.error, a bad CRC, an "encrypted" flag
        blob = None
    if blob is None or hashlib.sha256(blob).hexdigest() != digest:
        raise Refused("ไฟล์ในชุดอัปเดตเสีย (%s) — โหลดใหม่ ไม่เปลี่ยนอะไร" % rel)
    return blob


def apply(kit: Path, z: zipfile.ZipFile, new: dict, writes: list[str], removes: list[str],
          old: dict | None = None) -> None:
    """Back up, then change. Every byte is read and checked before the first file is touched; the backup is built
    beside the last one (PENDING) and replaces it only when this update is complete; a failure part-way puts it back
    before the error goes on, and the last update's backup is still there for `undo`."""
    data = {rel: _member(z, rel, new["files"][rel]) for rel in writes}

    pending = kit / PENDING
    if pending.exists():
        shutil.rmtree(pending)                       # unfinished and unread: `recover` already ran
    (pending / "files").mkdir(parents=True)
    record = {"to": new["sig"], "from": (old or {}).get("sig"), "replaced": [], "added": [],
              "removed": list(removes), "had_manifest": (kit / MANIFEST).is_file()}
    for rel in writes:
        record["replaced" if (kit / rel).is_file() else "added"].append(rel)
    for rel in record["replaced"] + record["removed"]:
        dst = pending / "files" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(kit / rel, dst)
    if record["had_manifest"]:
        shutil.copy2(kit / MANIFEST, pending / MANIFEST)
    # Written last: a backup folder without it never finished, and the kit had not been touched yet.
    (pending / "backup.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")

    try:
        for rel in writes:
            _put(kit / rel, data[rel])
        for rel in removes:
            (kit / rel).unlink()
        # Last: an installed manifest that names this update means every file of it is in place (`recover`).
        _put(kit / MANIFEST, json.dumps(new, ensure_ascii=False, indent=1).encode("utf-8"))
    except BaseException:
        restore(kit, pending)
        raise
    _promote(kit)


def _promote(kit: Path) -> None:
    """The finished update's backup becomes the one `undo` uses."""
    done = kit / BACKUP
    if done.exists():
        shutil.rmtree(done)
    os.replace(kit / PENDING, done)


def recover(kit: Path) -> str | None:
    """An update the last run did not finish (the window closed, the power went, Windows restarted): finish its
    swap or take it back -- before anything else, so the kit is one version and `undo` goes to the one before it
    (review 28 Nov: a re-run over a half-written kit used to back up the half-written files as "the old version")."""
    pending = kit / PENDING
    if not pending.exists():
        return None
    try:
        record = json.loads((pending / "backup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        shutil.rmtree(pending)                       # cut short while backing up: the kit was not touched
        return None
    now = installed_manifest(kit)
    if now is not None and now.get("sig") == record.get("to") and record.get("from") != record.get("to"):
        _promote(kit)                                # every file was written; only the swap was cut short
        return "finished"
    restore(kit, pending)
    return "rolled back"


def restore(kit: Path, backup: Path | None = None) -> dict:
    """Put a backup back (the last update's, or `backup`), then drop it. Returns its record."""
    backup = backup or kit / BACKUP
    try:
        record = json.loads((backup / "backup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused("ไม่มีรุ่นก่อนให้ย้อน (ยังไม่เคยอัปเดต หรือย้อนไปแล้ว)") from None
    named = record.get("added", []) + record.get("replaced", []) + record.get("removed", [])
    if not all(is_managed(rel) for rel in named):
        raise Refused("ข้อมูลสำรองอ่านไม่ได้ — ไม่ย้อน")
    for rel in record.get("added", []):
        path = kit / rel
        if path.is_file():
            path.unlink()
    for rel in record.get("replaced", []) + record.get("removed", []):
        _put(kit / rel, (backup / "files" / rel).read_bytes())
    if record.get("had_manifest"):
        _put(kit / MANIFEST, (backup / MANIFEST).read_bytes())
    elif (kit / MANIFEST).is_file():
        (kit / MANIFEST).unlink()
    shutil.rmtree(backup)
    return record


# --- the update site (booth_run.py) ----------------------------------------------------------------------------------

def download_token(guest_key: str) -> str:
    """What the update site asks for. Derived from GUEST_SYNC_KEY for this one purpose: the site keeps only its sha256,
    and neither it nor the token can sign anything (`_sign_key` is another derivation)."""
    if not guest_key:
        raise ValueError("no GUEST_SYNC_KEY")
    return hmac.new(guest_key.encode("utf-8"), DOWNLOAD_CONTEXT, hashlib.sha256).hexdigest()


def update_url(kit: Path) -> str | None:
    """The update site's address with a closing "/", or None: BOOTH_UPDATE_URL=off, or an address that is not https
    (plain http only to this machine itself, for tests)."""
    raw = env_value(kit, "BOOTH_UPDATE_URL")
    if raw.lower() in _OFF:
        return None
    url = raw or UPDATE_URL
    low = url.lower()
    if not (low.startswith("https://") or low.startswith(("http://127.0.0.1:", "http://localhost:"))):
        return None
    return url if url.endswith("/") else url + "/"


def held(kit: Path) -> set[str]:
    try:
        data = json.loads((kit / HOLD).read_text(encoding="utf-8"))
        return {s for s in data.get("sigs", []) if isinstance(s, str)}
    except (OSError, ValueError, AttributeError):
        return set()


def _hold(kit: Path, sig, on: bool) -> None:
    if not isinstance(sig, str) or not sig:
        return
    sigs = [s for s in sorted(held(kit)) if s != sig] + ([sig] if on else [])
    try:
        _put(kit / HOLD, json.dumps({"sigs": sigs[-20:]}).encode("utf-8"))
    except OSError:                                  # a hold that cannot be written: the next update is still checked
        pass


def _get(url: str, token: str, headers: dict | None, limit: int, timeout: float, into: Path | None = None) -> bytes:
    req = urllib.request.Request(url, headers=dict({"Authorization": "Bearer " + token,
                                                    "User-Agent": "emma-scan-booth"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if into is None:
            blob = r.read(limit + 1)
            if len(blob) > limit:
                raise Refused("เว็บอัปเดตส่งไฟล์ใหญ่ผิดปกติ — ไม่ใช้")
            return blob
        got = 0
        with into.open("wb") as fh:
            for block in iter(lambda: r.read(1 << 16), b""):
                got += len(block)
                if got > limit:
                    raise Refused("เว็บอัปเดตส่งไฟล์ใหญ่ผิดปกติ — ไม่ใช้")
                fh.write(block)
        return b""


def remote_manifest(base: str, key: str, headers: dict | None = None, timeout: float = 20) -> dict:
    """The site's latest.json, signature and paths checked (Refused otherwise). OSError: the site cannot be reached."""
    raw = _get(base + REMOTE_MANIFEST, download_token(key), headers, MAX_MANIFEST, timeout)
    try:
        m = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused("latest.json บนเว็บอัปเดตอ่านไม่ได้") from None
    return check_signed(m, key)


def fetch_update(kit: Path, base: str, key: str, headers: dict | None = None, timeout: float = 120) -> dict:
    """Ask the site; download what is new into INBOX. {"what": ...}:

    same     -- the booth has these files already;   older -- the site has an older one than the booth;
    held     -- `undo` took this version back;       runtime -- it needs what the booth lacks ("problems": the full kit);
    ready    -- downloaded, every file's hash checked: "path" (apply it with `run`).
    Every answer carries "manifest" (the site's). Refused / OSError as `remote_manifest`, and for the zip."""
    m = remote_manifest(base, key, headers)
    old = installed_manifest(kit)
    out = {"manifest": m}
    if old is not None and (m["sig"] == old.get("sig") or m["code"] == old.get("code")):
        return dict(out, what="same")
    if old is not None and _built(m) < _built(old):
        return dict(out, what="older")
    if m["sig"] in held(kit):
        return dict(out, what="held")
    problems = runtime_problems(kit, m["runtime"])
    if problems:
        return dict(out, what="runtime", problems=problems)
    inbox = kit / INBOX
    target = inbox / ("emma-scan-booth-update-%s.zip" % m["code"])
    if target.is_file():
        try:
            with zipfile.ZipFile(target) as z:
                if read_manifest(z, key)["sig"] == m["sig"]:
                    return dict(out, what="ready", path=target)
        except Exception:                            # a damaged earlier download: fetched again below
            pass
    inbox.mkdir(exist_ok=True)
    part = inbox / "download.part"
    try:
        _get(base + REMOTE_ZIP, download_token(key), headers, MAX_ZIP, timeout, into=part)
        with zipfile.ZipFile(part) as z:
            got = read_manifest(z, key)
            if got["sig"] != m["sig"]:
                # Published again between the two requests: the next ask gets the pair.
                raise Refused("เว็บอัปเดตเพิ่งเปลี่ยนรุ่นระหว่างโหลด — ลองรอบหน้า")
            for rel, digest in got["files"].items():
                _member(z, rel, digest)              # every byte checked now, not when the booth is stopped for it
        os.replace(part, target)
    finally:
        if part.exists():
            part.unlink()
    for other in inbox.glob("emma-scan-booth-update-*.zip"):
        if other != target:
            other.unlink()
    return dict(out, what="ready", path=target)


def clear_inbox(kit: Path) -> None:
    inbox = kit / INBOX
    if inbox.is_dir():
        shutil.rmtree(inbox, ignore_errors=True)


# --- the command -------------------------------------------------------------------------------------------------

def choose(paths: list[Path], key: str, explicit: bool) -> tuple[Path, dict] | None:
    """The newest valid update of `paths`. A bad one named on purpose is refused; found ones are only skipped."""
    found = []
    for path in paths:
        try:
            with zipfile.ZipFile(path) as z:
                found.append((path, read_manifest(z, key)))
        except Refused as why:
            if explicit:
                raise
            print("  ข้าม %s: %s" % (path.name, why))
        except Exception:        # not a zip, half a download, a damaged directory: one odd file must not stop the rest
            if explicit:
                raise Refused("เปิด %s ไม่ได้ (zip เสีย หรือยังโหลดไม่เสร็จ)" % path.name) from None
            print("  ข้าม %s: เปิดไม่ได้ (zip เสีย หรือยังโหลดไม่เสร็จ)" % path.name)
    if not found:
        return None
    return max(found, key=lambda pm: _built(pm[1]))


def run(kit: Path, target: str | None, *, port: int = BOOTH_PORT) -> int:
    """0 = updated, 3 = nothing to change, 1 = refused (nothing changed)."""
    if (kit / ".git").exists():
        raise Refused("นี่คือรีโป ไม่ใช่ชุดตู้ — ตัวอัปเดตใช้กับโฟลเดอร์ emma-scan-booth เท่านั้น")
    if booth_running(port):
        raise Refused("ตู้ยังเปิดอยู่ — ปิดหน้าต่างดำ \"Emma - Scan booth\" ก่อน แล้วดับเบิลคลิก update-scan-booth.cmd อีกครั้ง")
    target = (target or "").strip() or None
    recovered = recover(kit)
    if recovered == "rolled back":
        print("อัปเดตครั้งก่อนไม่เสร็จ (หน้าต่างถูกปิด/ไฟดับ) — ย้อนไฟล์ที่ค้างกลับแล้ว")
    elif recovered == "finished":
        print("อัปเดตครั้งก่อนเสร็จแล้ว (เก็บข้อมูลสำรองให้ undo ได้)")
    old = installed_manifest(kit)
    if target is not None and target.lower() == "undo":
        if recovered == "rolled back":                 # that was the way back already: not one version further
            print("ตอนนี้: %s" % label(old))
            return 0
        record = restore(kit)
        # Not downloaded again by booth_run.py (it would be back within minutes); a newer version is.
        _hold(kit, record.get("to"), True)
        clear_inbox(kit)
        print("ย้อนกลับแล้ว — ตอนนี้: %s" % label(installed_manifest(kit)))
        print("ตู้จะไม่ลงรุ่นที่ย้อนออกมานี้เองอีก — ลงเองเมื่อมีรุ่นใหม่กว่าบนเว็บอัปเดต")
        return 0
    print("ตู้นี้ตอนนี้: %s" % label(old))
    key = guest_key(kit)
    if not key:
        raise Refused("ไม่มี GUEST_SYNC_KEY ใน .env ของตู้ — ตรวจลายเซ็นของชุดอัปเดตไม่ได้ ไม่เปลี่ยนอะไร")
    paths = [Path(target)] if target else candidates(kit)
    picked = choose(paths, key, explicit=bool(target))
    if picked is None:
        where = downloads_dir()
        raise Refused("ไม่พบ emma-scan-booth-update.zip ที่ใช้ได้ใน %s — เปิดลิงก์แล้วโหลดไฟล์ก่อน (ไม่ต้องแตก zip)"
                      % (where or "Downloads"))
    path, new = picked
    print("ชุดอัปเดต: %s — %s" % (path.name, label(new)))
    if old and _built(new) < _built(old):
        raise Refused("ที่ลงอยู่ใหม่กว่าไฟล์นี้ — ไม่เปลี่ยน (จะย้อนรุ่น: update-scan-booth.cmd undo)")
    problems = runtime_problems(kit, new["runtime"])
    if problems:
        raise Refused("รุ่นนี้ต้องการของที่ตู้ไม่มี: %s\n       ต้องลงชุดเต็มใหม่ (USB) — ตู้ไม่ถูกเปลี่ยน"
                      % "; ".join(problems))
    with zipfile.ZipFile(path) as z:
        writes, removes = plan(kit, new, old)
        if not writes and not removes:
            if old is None or old.get("sig") != new["sig"]:
                _put(kit / MANIFEST, json.dumps(new, ensure_ascii=False, indent=1).encode("utf-8"))
            print("เป็นรุ่นนี้อยู่แล้ว ไม่มีอะไรต้องเปลี่ยน")
            return 3
        apply(kit, z, new, writes, removes, old)
    _hold(kit, new["sig"], False)                    # put back on purpose (a zip named by hand): no longer held
    print("อัปเดตแล้ว: เปลี่ยน %d ไฟล์%s — %s" % (len(writes), (" ลบ %d" % len(removes)) if removes else "",
                                               label(new)))
    print("ไม่ได้แตะ .env, แขกที่สแกน (data\\faces\\booth), ล็อกอินของจอ (data\\booth-screen), python, โมเดล")
    print("ถ้ารุ่นใหม่มีปัญหา: update-scan-booth.cmd undo")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("zip", nargs="?", help="an update zip, or 'undo'")
    ap.add_argument("--kit", type=Path, help="(tests) the kit folder; default: the folder this script is in")
    ap.add_argument("--port", type=int, default=BOOTH_PORT)
    args = ap.parse_args(argv)
    kit = args.kit or ROOT
    if args.kit is None:
        exe = kit / "python" / "python.exe"
        # The runtime check measures the interpreter running this: it must be the kit's own.
        if not exe.is_file() or Path(sys.executable).resolve() != exe.resolve():
            print("[ !! ] ใช้ผ่าน update-scan-booth.cmd ในโฟลเดอร์ชุดตู้เท่านั้น")
            return 1
    try:
        return run(kit, args.zip, port=args.port)
    except Refused as why:
        print("[ !! ] %s" % why)
        return 1
    except Exception as exc:       # a file Windows would not let go of, a full disk: `apply` has put the old files back
        print("[ !! ] อัปเดตไม่สำเร็จ: %s\n       ไฟล์เดิมถูกคืนแล้ว — ปิดโปรแกรมที่เปิดไฟล์ในโฟลเดอร์นี้อยู่ แล้วรัน "
              "update-scan-booth.cmd อีกครั้ง (ไฟล์ที่ค้างจากครั้งนี้ถูกคืนก่อนเสมอ)" % exc)
        return 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())
