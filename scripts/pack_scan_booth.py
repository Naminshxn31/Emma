#!/usr/bin/env python3
"""
The scan booth for ANOTHER Windows PC, as one folder: copy, double-click, done.

    .venv\\Scripts\\python scripts/pack_scan_booth.py            # -> .tmp/scan-booth-kit/emma-scan-booth(.zip)
    .venv\\Scripts\\python scripts/pack_scan_booth.py --force    # rebuild over an old kit (never one with guests in it)
    .venv\\Scripts\\python scripts/pack_scan_booth.py --update   # only the code, signed (~3 MB) -> download/
    .venv\\Scripts\\python scripts/pack_scan_booth.py --update --publish   # ...and onto the update site: the booths
                                                                          # install it by themselves (8 Dec)
    .venv\\Scripts\\python scripts/pack_scan_booth.py --seen     # what each booth runs, as it last told the site

`--update` (owner 28 Nov: "ทำไมต้อง copy ทุกครั้งที่แก้ไม่มีวิธีอื่นหรอ"): every fix of 27 Nov went to the booth as the
whole 447 MB kit, of which ~6 MB had changed. The update is that part only (`pack_code`), no .env, signed with a key
derived from GUEST_SYNC_KEY; the booth's update-scan-booth.cmd (scripts/booth_update.py) checks the signature, refuses
an update its Python/packages/model cannot run, and replaces the code -- never .env, the guests or the screen's
sign-in. Both the kit and the update carry kit-version.json (the same manifest).

Owner, 26 Nov 2026 (event day two): "ตู้เป็นคอม Windows อีกเครื่อง". The setup in
docs/emma-scan-booth-rehearsal.md section 1 is Python 3.14 + the whole requirements.txt (torch,
transformers, playwright: ~1 GB from the venue Wi-Fi) + a face model from the internet + hand-copied
.env lines and a certificate -- on a machine nobody here has used, on the day. This packs what the
booth actually runs, from this PC where `check-scan-booth.cmd` already says ready:

* **python/** -- this venv's own interpreter (3.14, copied from its base install, so the binary
  packages below are for exactly it) with a `python314._pth`: environment variables and anything
  installed on the booth PC cannot change what it imports. The Visual C++ runtime DLLs ride along
  (onnxruntime / OpenCV need msvcp140; a fresh Windows may not have it), as one set from System32 --
  a newer msvcp140 beside an older vcruntime140 is a known crash.
* **site-packages** -- only the distributions the booth imports (`ROOTS`) and what they require,
  file by file from their RECORD: no torch, no transformers. The voice lines are already rendered
  (data/faces/voice), so nothing on the booth renders speech.
* **the booth** -- app/ (all of it: the booth imports across it, and a missing module is a crash at the
  first guest, not at start), scripts/booth_app.py, client/booth.html, the notice (approved ones: no
  `*.draft.txt`), the face model
  (detection + recognition only, as fetch_face_model.py fetches), the robot's certificate (never its key).
* **.env** -- only the keys the booth reads (`ENV_KEYS`): BOOTH_*, GUEST_SYNC_*, the voice keys and
  the face settings. NO Gemini key, no WS_TOKEN, nothing else of this PC's -- nor BOOTH_BROWSER, a path
  on this PC (`ENV_THIS_PC`). It still holds GUEST_SYNC_KEY and BOOTH_PIN: the kit is a key -- USB, not
  a chat or a cloud drive.
* start-scan-booth.cmd / check-scan-booth.cmd -- the repo's own, which prefer python\\python.exe
  when it is there (one copy of the launch steps, not two).

Not packed: this PC's booth store (data/faces/booth) -- the new PC starts empty, and a kit that
already holds guests is refused as a target to rebuild over.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / ".tmp" / "scan-booth-kit"
NAME = "emma-scan-booth"
#: The update the booth downloads (booth_update.UPDATE_GLOB finds it, and "... (1).zip" when downloaded twice).
UPDATE_NAME = "emma-scan-booth-update.zip"

#: What the booth imports from outside the standard library (measured 26 Nov: the modules loaded by
#: booth_app + a face detection + the voice cache = cv2, dotenv, insightface, numpy, onnxruntime and
#: insightface's own requirements). Their requirements are added by `closure`.
#: pillow: the souvenir photo's frames are drawn with it (app/booth_photos.py, 27 Nov).
#: cryptography: the staff phone's HTTPS -- the booth's own name-constrained CA and its leaf (app/booth_phone_tls.py,
#: 28 Nov). A package the older kits lack, so booth_update refuses the small update for them: the full kit once.
ROOTS = ("insightface", "onnxruntime", "opencv-python", "numpy", "python-dotenv", "pillow", "cryptography")

#: Exact .env names the booth reads (settings the booth modules use, scripts/booth_app.py's getenv).
#: Prefixes, not a list, for BOOTH_ and GUEST_SYNC_: a key added to the booth tomorrow must not be
#: the one line the new PC is missing.
#: GUEST_ARCHIVE_ (29 Nov): the project computer's copy, GUEST_ARCHIVE_URL / _CERT (app/guest_archive.py).
ENV_PREFIXES = ("BOOTH_", "GUEST_SYNC_", "GUEST_ARCHIVE_")
ENV_KEYS = {
    # app.config checks PROJECT_NAME against the project's identity for the condo profile (the default):
    # without these the kit dies at import ("PROJECT_NAME does not match PROJECT_ID", found by running it
    # outside the repo -- this PC runs ASSISTANT_PROFILE=joke and never takes that path).
    "ASSISTANT_PROFILE", "PROJECT_ID", "PROJECT_NAME", "INVENTORY_PROJECT",
    "GEMINI_VOICE", "TTS_PROVIDER",          # the cache key of the rendered voice lines (app/voice.py)
    "FACE_APPROACH_THRESHOLD", "FACE_CONSENT_DAYS", "FACE_DET_SIZE", "FACE_MIN_PX", "FACE_MODEL_PACK",
    "FACE_REQUIRE_CONSENT", "FACE_THREADS", "FACE_THRESHOLD",
}
#: Never, whatever a prefix says.
ENV_NEVER = re.compile(r"(GEMINI_API_KEY|WS_TOKEN|ROBOT_TOKEN|MIRROR_TOKEN|EVENT_CONTROL_KEY|SUPABASE|OPENAI|ELEVENLABS)")
#: The booth reads it, but its value is THIS PC's (review 27 Nov): BOOTH_BROWSER is a path to a browser here. On
#: the booth PC a path that is not there does not fall back to Chrome/Edge -- `screen_browser` finds nothing, and the
#: screen opens as a plain tab that wants F11 on a PC with no keyboard. Left out, the booth finds its own browser
#: (Chrome first, else Edge, in the standard places); staff set it in that PC's .env only if it needs one.
#: GUEST_ARCHIVE_DIR is where THIS computer keeps the copy (scripts/guest_archive.py): nothing a booth reads.
ENV_THIS_PC = {"BOOTH_BROWSER", "GUEST_ARCHIVE_DIR"}

#: Notices nobody approved: never on a booth (booth.policy_path reads event-guest-<version>.txt only, but a draft in
#: the kit is words a booth could be pointed at by renaming a file -- data/policies/event-guest-v2.draft.txt, 27 Nov;
#: the kit is rebuilt when the owner approves it, as every notice change is).
POLICY_SKIP = ("*.draft.txt",)

#: The model files fetch_face_model.py fetches for the default pack (detection + recognition only).
MODEL_FILES = {"auraface": ("scrfd_10g_bnkps.onnx", "glintr100.onnx", "LICENSE.md")}

#: The Visual C++ runtime, one consistent set (see the docstring).
CRT = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
       "concrt140.dll")

#: Not needed to run a booth, and big.
LIB_SKIP = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "lib2to3"}

PTH = "Lib\nDLLs\nLib\\site-packages\nimport site\n"


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def closure(roots=ROOTS) -> list[metadata.Distribution]:
    """The installed distributions `roots` need, their requirements' markers judged for THIS
    interpreter (the kit runs this interpreter), extras never."""
    from packaging.requirements import Requirement

    seen: dict[str, metadata.Distribution] = {}
    todo = list(roots)
    while todo:
        name = _norm(todo.pop())
        if name in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            raise SystemExit("ไม่มี %s ใน .venv ของเครื่องนี้ — สร้างชุดตู้จาก venv ที่ตู้รันผ่านแล้วเท่านั้น" % name)
        seen[name] = dist
        for raw in dist.requires or []:
            req = Requirement(raw)
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            todo.append(req.name)
    return [seen[k] for k in sorted(seen)]


def env_lines(text: str) -> list[str]:
    """The lines of a .env the booth reads, verbatim, nothing else."""
    keep = []
    for line in text.splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Z0-9_]+)\s*=", line.lstrip("﻿"))
        if not m:
            continue
        key = m.group(1)
        if ENV_NEVER.search(key) or key in ENV_THIS_PC:
            continue
        if key in ENV_KEYS or key.startswith(ENV_PREFIXES):
            keep.append(line.rstrip())
    return keep


def _keys_set(text: str) -> list[str]:
    """The keys a .env gives a value (for the note on what was left out)."""
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*\S", line.lstrip("﻿"))
        if m:
            out.append(m.group(1))
    return out


def has_guests(kit: Path) -> bool:
    store = kit / "data" / "faces" / "booth"
    return store.is_dir() and any(p.is_file() for p in store.rglob("*"))


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _copy_tree(src: Path, dst: Path, skip_top: set[str] = frozenset(), skip_names: tuple[str, ...] = ()) -> None:
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        if rel.parts and rel.parts[0] in skip_top:
            continue
        if any(fnmatch.fnmatch(path.name.lower(), pattern) for pattern in skip_names):
            continue
        if path.is_file():
            _copy(path, dst / rel)


def pack_policies(kit: Path) -> None:
    """The notices a booth may show (approved ones only: POLICY_SKIP)."""
    _copy_tree(ROOT / "data" / "policies", kit / "data" / "policies", skip_names=POLICY_SKIP)


def pack_python(kit: Path) -> None:
    base = Path(sys.base_prefix)
    py = kit / "python"
    for name in ("python.exe", "python3.dll", "python%d%d.dll" % sys.version_info[:2], "LICENSE.txt"):
        _copy(base / name, py / name)
    _copy_tree(base / "DLLs", py / "DLLs")
    _copy_tree(base / "Lib", py / "Lib", LIB_SKIP)
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    missing = [n for n in CRT if not (system / n).is_file()]
    if missing:
        raise SystemExit("ไม่มี Visual C++ runtime ใน System32: %s" % ", ".join(missing))
    for name in CRT:
        _copy(system / name, py / name)
    (py / ("python%d%d._pth" % sys.version_info[:2])).write_text(PTH, encoding="ascii")


def pack_packages(kit: Path) -> list[str]:
    site = kit / "python" / "Lib" / "site-packages"
    names = []
    for dist in closure():
        names.append("%s %s" % (dist.metadata["Name"], dist.version))
        if dist.files is None:
            # No RECORD = no list of what to copy: a kit without it is a crash at the first import on the booth.
            raise SystemExit("%s ไม่มี RECORD — ติดตั้งใหม่ด้วย pip ก่อนสร้างชุด" % dist.metadata["Name"])
        for f in dist.files:
            if f.parts and f.parts[0] == "..":      # console scripts in Scripts\: nothing runs them
                continue
            src = Path(dist.locate_file(f))
            if src.is_file():
                _copy(src, site / f)
    return names


#: The booth's own typeface (owner 27 Nov: "ฟ้อนก็เอา kantalad"): Jipatype's Kantalad, licensed by the owner and
#: gitignored, so a fresh checkout does not have it. Copied from client/assets/ceremony-show/fonts/ (the film's) into
#: client/assets/booth-theme/fonts/. A kit without one of them opens every screen in Segoe UI -- a booth that works
#: but is not the one the owner approved -- so packing stops instead.
THEME_FONT_PREFIX = "fonts/Kantalad-"


def theme_font_problems(theme_files, theme_dir: Path) -> list[str]:
    """The Kantalad faces the booth serves (`theme_files`, booth_app.THEME_FILES) that are not here as real fonts:
    missing, empty, or not OpenType (CFF OpenType starts "OTTO" -- a renamed .woff2 would be dropped by Chrome in
    silence and the screen drawn in the fallback face)."""
    out = []
    for rel in sorted(r for r in theme_files if r.startswith(THEME_FONT_PREFIX)):
        path = theme_dir / rel
        if not path.is_file():
            out.append("%s: missing" % rel)
            continue
        with path.open("rb") as fh:
            head = fh.read(4)
        if head != b"OTTO":
            out.append("%s: not an OpenType font" % rel)
    return out


def check_theme_fonts(root: Path = ROOT) -> None:
    """Stop the pack when a listed Kantalad face is not here (theme_font_problems), saying how to fix it."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("booth_app_for_pack", root / "scripts" / "booth_app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    theme = root / "client" / "assets" / "booth-theme"
    problems = theme_font_problems(app.THEME_FILES, theme)
    if not any(rel.startswith(THEME_FONT_PREFIX) for rel in app.THEME_FILES):
        problems.append("booth_app.THEME_FILES lists no Kantalad face")
    if problems:
        raise SystemExit("ฟอนต์ Kantalad ของตู้ไม่ครบ — ก๊อป Kantalad-Regular/Medium/SemiBold/Bold.otf จาก "
                         "client/assets/ceremony-show/fonts/ ไปที่ client/assets/booth-theme/fonts/ แล้วสร้างชุดใหม่\n  "
                         + "\n  ".join(problems))


#: The files `pack_code` writes and an update carries -- the only ones booth_update.py ever writes (`is_managed`).
CMD_FILES = ("start-scan-booth.cmd", "check-scan-booth.cmd", "update-scan-booth.cmd")


def _updater():
    """scripts/booth_update.py, the booth's side: its list of what an update may touch and its signature are the
    ones this side packs with (one copy of each, not two)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("booth_update_for_pack", ROOT / "scripts" / "booth_update.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _site():
    """scripts/booth_update_site.py: the update site the booths ask (owner 8 Dec: they update themselves)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("booth_update_site_for_pack", ROOT / "scripts" / "booth_update_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pack_code(kit: Path) -> None:
    """The part of the kit that changes when the booth is fixed (~6 MB): what `--update` carries and the booth's
    update-scan-booth.cmd replaces. Python, the face model and .env are `pack_booth`'s."""
    from app.config import settings
    from app.data_sources import source_path

    check_theme_fonts()               # before anything is copied: a kit without the booth's type is not a kit

    for path in (ROOT / "app").rglob("*.py"):
        if "__pycache__" not in path.parts:
            _copy(path, kit / path.relative_to(ROOT))
    # app.config reads the source registry and the project's identity at import (Settings.__post_init__):
    # without them the booth dies before its first line (found by running the kit outside the repo).
    identity = source_path("project_identity", settings.project_id).relative_to(ROOT).as_posix()
    for rel in ("scripts/booth_app.py", "scripts/booth_update.py", "scripts/booth_run.py",
                "client/booth.html", "client/booth-admin.html",
                "client/booth-phone.html", "client/booth-phone-cert.html",
                "data/registry/source_registry.json", identity):
        _copy(ROOT / rel, kit / rel)
    for rel in CMD_FILES:
        # CRLF whatever this checkout has: cmd.exe misreads LF-only batch files around labels.
        text = (ROOT / rel).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        (kit / rel).write_bytes(text)
    pack_policies(kit)
    # The souvenir photo's frames and the font their date is drawn with.
    _copy_tree(ROOT / "data" / "booth" / "frames", kit / "data" / "booth" / "frames")
    # The check-in kiosk's look for the booth's screens (fonts, sky, earth): booth_app serves its listed files at
    # /theme/ -- a kit without them opens a booth in the browser's fallback type on a bare background.
    _copy_tree(ROOT / "client" / "assets" / "booth-theme", kit / "client" / "assets" / "booth-theme")
    voice = ROOT / "data" / "faces" / "voice"
    for wav in voice.glob("*.wav"):
        _copy(wav, kit / "data" / "faces" / "voice" / wav.name)

    cert = Path(os.getenv("GUEST_SYNC_CERT", "").strip() or ROOT / "certs" / "lan-cert.pem")
    if not cert.is_absolute():
        cert = ROOT / cert
    if not cert.is_file():
        raise SystemExit("ไม่มีใบรับรองของหุ่น %s" % cert)
    if "PRIVATE KEY" in cert.read_text(encoding="ascii", errors="replace"):
        raise SystemExit("%s มีกุญแจลับ — ใบรับรองเท่านั้น" % cert)
    _copy(cert, kit / "certs" / "lan-cert.pem")


def model_files() -> dict[str, Path]:
    """The face model the kit carries, by its path in the kit."""
    from app.config import settings

    pack = settings.face_model_pack
    if pack not in MODEL_FILES:
        raise SystemExit("ชุดตู้รู้จักแต่โมเดล %s (FACE_MODEL_PACK=%s)" % (", ".join(MODEL_FILES), pack))
    out = {}
    for name in MODEL_FILES[pack]:
        src = ROOT / "data" / "faces" / "models" / pack / name
        if not src.is_file():
            raise SystemExit("ไม่มี %s — รัน scripts/fetch_face_model.py ก่อน" % src.relative_to(ROOT))
        out["data/faces/models/%s/%s" % (pack, name)] = src
    return out


def pack_booth(kit: Path) -> None:
    pack_code(kit)
    for rel, src in model_files().items():
        _copy(src, kit / rel)

    env_text = (ROOT / ".env").read_text(encoding="utf-8")
    lines = env_lines(env_text)
    left = sorted(ENV_THIS_PC & set(_keys_set(env_text)))
    if left:
        print("ไม่ใส่ %s ในชุดตู้ (ค่าของเครื่องนี้) — ตู้หาเบราว์เซอร์เอง: Chrome ก่อน ไม่มีค่อย Edge" % ", ".join(left))
    # The cert is where the kit put it, whatever this PC's path was.
    lines = [l for l in lines if not re.match(r"\s*GUEST_SYNC_CERT\s*=", l)] + ["GUEST_SYNC_CERT=certs/lan-cert.pem"]
    # BOOTH_PIN: without it staff cannot withdraw anybody at that booth. BOOTH_RETURN_URL: the check-in
    # kiosk sits on the booth PC (doc section 0) -- without it a guest is never handed back.
    missing = [k for k in ("BOOTH_CONSENT_UNTIL", "BOOTH_CONTROLLER", "BOOTH_CONTACT", "BOOTH_PIN",
                           "BOOTH_RETURN_URL", "GUEST_SYNC_URL", "GUEST_SYNC_KEY")
               if not any(re.match(r"\s*(?:export\s+)?%s\s*=\s*\S" % k, l) for l in lines)]
    if missing:
        raise SystemExit("ตั้งใน .env ของเครื่องนี้ก่อน: %s" % ", ".join(missing))
    (kit / ".env").write_text(
        "# Emma scan booth -- packed by scripts/pack_scan_booth.py from the robot-deploy PC.\n"
        "# Holds GUEST_SYNC_KEY and BOOTH_PIN: keep this folder like a key.\n"
        + "\n".join(lines) + "\n", encoding="utf-8")


README = """ตู้สแกนหน้าของ Emma — ชุดสำหรับคอม Windows อีกเครื่อง
================================================

ไม่ต้องลง Python (ต้องอยู่ Wi-Fi วงเดียวกับหุ่น — ถ้า Wi-Fi นั้นออกเน็ตได้ ตู้อัปเดตโปรแกรมเองด้วย ไม่มีเน็ตก็สแกนได้ตามปกติ)

1. ก๊อปโฟลเดอร์ emma-scan-booth ทั้งโฟลเดอร์ไปไว้บนเครื่องตู้ เช่น C:\\emma-scan-booth
   (ถ้าได้เป็น .zip ให้คลิกขวา > Extract All ก่อน — ห้ามรันจากใน zip)
2. ต่อ Wi-Fi วงเดียวกับหุ่น (วันนี้หุ่นอยู่ {robot})
3. ดับเบิลคลิก check-scan-booth.cmd — ทุกแถว [ ok ] และบรรทัดสุดท้าย "พร้อมซ้อม"
4. ปิด Camera Hub / แท็บที่ใช้กล้องอยู่ แล้วดับเบิลคลิก start-scan-booth.cmd เปิดค้างไว้
5. จอเปิดหน้าเช็กอิน {kiosk} เต็มจอเอง (Chrome หรือ Edge โปรไฟล์ของตู้ใน data\\booth-screen — ไม่ต้องกด F11)
   ข้อ 3 ขึ้น [ !! ] "จอตู้จะเปิดด้วย Edge" = ลง Google Chrome บนเครื่องตู้ก่อน (Edge อาจลืมล็อกอิน/สิทธิ์กล้องทุกครั้งที่เปิด)
   ครั้งแรกบนเครื่องนี้ ทำในหน้าต่างเต็มจอนั้น (ใช้ Parsec/คีย์บอร์ด): ล็อกอินเช็กอิน >
   กดค้าง ⚙ 1 วิ > ติ๊ก "เครื่องนี้มีตู้สแกนหน้าของ Emma" > อนุญาต "เครือข่ายภายใน" > รอ "ตู้สแกนหน้าตอบแล้ว" > บันทึก
6. ลองหนึ่งคน: เช็กอิน > "ให้ Emma จำหน้า" > อนุญาตกล้องของ 127.0.0.1:8771 (เลือกแบบจำไว้ ไม่ใช่ "ครั้งนี้เท่านั้น")
   แตะช่องชื่อ = คีย์บอร์ดของตู้ขึ้นเอง (ไทย/อังกฤษ)
7. ออกจากเต็มจอ: Alt+F4 (คีย์บอร์ด/Parsec) ตู้ยังทำงานในหน้าต่างคำสั่ง · เปิดจอกลับ: ดับเบิลคลิก start-scan-booth.cmd อีกครั้ง
   ลงชุดเต็มใหม่ทับ: เก็บโฟลเดอร์ data\\booth-screen ของเครื่องนี้ไว้ (ล็อกอิน/สิทธิ์กล้อง) ไม่งั้นทำข้อ 5–6 ใหม่

อัปเดตโปรแกรม — ตู้อัปเดตเองผ่านเน็ต (ตั้งแต่ 8 ธ.ค. 2569) ไม่ต้องทำอะไรที่ตู้:
  เปิดตู้ด้วย start-scan-booth.cmd ไว้ตามปกติ ตู้ถามรุ่นใหม่จากเว็บอัปเดตทุก 10 นาที โหลดและตรวจลายเซ็นเอง
  แล้วติดตั้งตอนไม่มีแขกที่ตู้ 2 นาที (ตู้เริ่มใหม่เองไม่กี่วินาที จอหน้าเช็กอินไม่ปิด) — บรรทัด [อัปเดต ...] ในหน้าต่างดำบอกทุกครั้ง
  ไม่แตะ .env / แขกที่สแกน (data\\faces\\booth) / ล็อกอินของจอ (data\\booth-screen)
  ปิดอัปเดตอัตโนมัติ: ใส่บรรทัด BOOTH_UPDATE_URL=off ใน .env
  รุ่นใหม่มีปัญหา: ปิดหน้าต่างดำ "Emma - Scan booth" > เปิด cmd ในโฟลเดอร์นี้ พิมพ์  update-scan-booth.cmd undo
     = กลับรุ่นก่อน และตู้จะไม่ลงรุ่นนั้นซ้ำเอง (ลงเองเมื่อมีรุ่นใหม่กว่า) > ดับเบิลคลิก start-scan-booth.cmd
  ขึ้น "ต้องลงชุดเต็ม (USB)" = รุ่นนี้ต้องการ Python/โมเดลใหม่: ใช้ชุดเต็มจาก USB (ตู้ไม่ถูกเปลี่ยน)

อัปเดตด้วยมือ (เครื่องตู้ไม่มีเน็ต):
  1. โหลด emma-scan-booth-update.zip จากลิงก์ที่ทีมส่งให้ ลง Downloads (ไม่ต้องแตก zip)
  2. ปิดหน้าต่างดำ "Emma - Scan booth"
  3. ดับเบิลคลิก update-scan-booth.cmd ในโฟลเดอร์นี้ — เปลี่ยนเฉพาะโปรแกรม
  4. ดับเบิลคลิก start-scan-booth.cmd

ข้อ 3 ขึ้น "ติดต่อหุ่นไม่ได้" ทั้งที่อยู่ Wi-Fi เดียวกัน = IP หุ่นเปลี่ยน: เปิดไฟล์ .env ในโฟลเดอร์นี้ด้วย Notepad
แก้บรรทัด GUEST_SYNC_URL=https://<ip หุ่นใหม่>:8004 (IP ดูจากหน้าคุมแอปบนหุ่น) บันทึก แล้วรันข้อ 3 ใหม่

โฟลเดอร์นี้มีกุญแจของหุ่น (GUEST_SYNC_KEY) กับ PIN ถอนความยินยอมใน .env —
ห้ามส่งผ่านแชท/คลาวด์ ลบออกจาก USB เมื่อก๊อปเสร็จ
แขกที่สแกนเก็บที่ data\\faces\\booth ของเครื่องตู้ (ลบเองตามวันที่บนข้อความแจ้ง เฉพาะตอนตู้เปิด)
คู่มือเต็ม: docs/emma-scan-booth-rehearsal.md ในรีโป condo-voice
"""


def _readme(kit: Path, env: str | None = None) -> None:
    """อ่านก่อน.txt from the kit's .env (or, for an update -- which has no .env -- the lines it would have)."""
    if env is None:
        env = (kit / ".env").read_text(encoding="utf-8")
    robot = re.search(r"GUEST_SYNC_URL\s*=\s*(\S+)", env)
    kiosk = re.search(r"BOOTH_RETURN_URL\s*=\s*(\S+)", env)
    text = README.format(robot=robot.group(1) if robot else "?",
                         kiosk=kiosk.group(1) if kiosk else "(หน้าเช็กอิน /kiosk)")
    # Windows line ends, written once: "\r\n" handed to write_text on Windows came out "\r\r\n" (its own newline
    # translation on top) -- every line of the kit's readme double-spaced in Notepad (found 27 Nov).
    (kit / "อ่านก่อน.txt").write_text(text, encoding="utf-8-sig", newline="\r\n")


def _zip(kit: Path, target: Path | None = None) -> Path:
    target = target or kit.with_suffix(".zip")
    part = target.with_name(target.name + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in sorted(kit.rglob("*")):
            if path.is_file():
                z.write(path, Path(NAME) / path.relative_to(kit))
    part.replace(target)
    return target


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _env_values(text: str) -> dict:
    from dotenv import dotenv_values

    return {k: (v or "") for k, v in dotenv_values(stream=io.StringIO(text)).items()}


def runtime_info() -> dict:
    """What the code of this build runs on: the booth's updater refuses an update whose runtime its kit does not have
    (a package added or upgraded here = the full kit again, not a booth that dies at its first import)."""
    return {"python": platform.python_version(),
            "packages": {_norm(d.metadata["Name"]): d.version for d in closure()},
            "models": {rel: src.stat().st_size for rel, src in model_files().items()}}


def _commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                             encoding="utf-8", timeout=10)
        return out.stdout.strip() or "?"
    except (OSError, subprocess.SubprocessError):
        return "?"


def write_manifest(kit: Path, env_text: str) -> dict:
    """kit-version.json: the managed files' hashes, what they run on, signed with the booth's GUEST_SYNC_KEY."""
    upd = _updater()
    key = _env_values(env_text).get("GUEST_SYNC_KEY", "").strip()
    if not key:
        raise SystemExit("ตั้ง GUEST_SYNC_KEY ใน .env ของเครื่องนี้ก่อน — ชุดอัปเดตเซ็นด้วยกุญแจนี้")
    manifest = upd.build_manifest(kit, built=datetime.now(upd.THAI).isoformat(timespec="seconds"), commit=_commit(),
                                  runtime=runtime_info(), guest_key=key)
    (kit / upd.MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


#: Values in this PC's .env that must never be in a file an update carries (it goes over a chat or plain HTTP).
_SECRET_KEY = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PIN")


def secret_problems(stage: Path, env_text: str) -> list[str]:
    """Files in a staged update that carry a secret: a .env, a private key, or any secret value of this PC's .env
    (long enough to search for: BOOTH_PIN's 4 digits would match half the code, and no file holds .env lines)."""
    values = {k: v.strip() for k, v in _env_values(env_text).items() if _SECRET_KEY.search(k) and len(v.strip()) >= 12}
    out = []
    for path in sorted(stage.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(stage).as_posix()
        if path.name.lower().startswith(".env"):
            out.append("%s: a .env" % rel)
            continue
        blob = path.read_bytes()
        if re.search(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----", blob):
            out.append("%s: a private key" % rel)
        out += ["%s: the value of %s" % (rel, k) for k, v in values.items() if v.encode("utf-8") in blob]
    return out


def pack_update(target: Path) -> tuple[Path, dict]:
    """The small zip (`pack_code` + อ่านก่อน.txt + kit-version.json, no .env, no Python, no model) that the booth's
    update-scan-booth.cmd applies. Safe to hand over a chat or plain HTTP: nothing secret in it (checked), and the
    booth refuses it unless its signature matches the booth's own GUEST_SYNC_KEY."""
    upd = _updater()
    env_text = (ROOT / ".env").read_text(encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Staged in the system's temp, not beside the target: download/ is the folder http.server lists (review 28 Nov:
    # files showed there before the secret check ran, and stayed if the pack was killed).
    with tempfile.TemporaryDirectory(prefix="booth-update-") as tmp:
        stage = Path(tmp) / NAME
        stage.mkdir()
        pack_code(stage)
        _readme(stage, "\n".join(env_lines(env_text)))
        strays = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*")
                        if p.is_file() and not upd.is_managed(p.relative_to(stage).as_posix()))
        if strays:
            # A file pack_code copies that the booth's updater would never write: the update and the full kit differ.
            raise SystemExit("pack_code copied files booth_update.MANAGED_* does not cover: %s" % ", ".join(strays))
        leaks = secret_problems(stage, env_text)
        if leaks:
            raise SystemExit("ชุดอัปเดตมีของลับ — ไม่สร้าง:\n  " + "\n  ".join(leaks))
        manifest = write_manifest(stage, env_text)
        _zip(stage, target)
    return target, manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--force", action="store_true", help="rebuild over an existing kit (not one with guests)")
    ap.add_argument("--no-zip", action="store_true")
    ap.add_argument("--update", action="store_true",
                    help="only the small signed update zip -> <out>/download/emma-scan-booth-update.zip")
    ap.add_argument("--publish", action="store_true",
                    help="with --update: put it on the update site; booths install it by themselves (8 Dec)")
    ap.add_argument("--seen", action="store_true", help="what each booth runs, as it last told the update site")
    args = ap.parse_args(argv)
    if args.seen:
        return _site().seen()
    if args.publish and not args.update:
        print("--publish ใช้คู่กับ --update")
        return 1
    if sys.platform != "win32" or sys.version_info[:2] != (3, 14):
        print("สร้างชุดตู้ได้บน Windows ด้วย .venv ของรีโปนี้ (Python 3.14) เท่านั้น")
        return 1
    if sys.prefix == sys.base_prefix:
        print("รันด้วย .venv\\Scripts\\python ของรีโป — ชุดตู้ก๊อปแพ็กเกจจาก venv ที่ตู้รันผ่านแล้ว")
        return 1
    if args.update:
        sys.path.insert(0, str(ROOT))
        os.chdir(ROOT)
        target, manifest = pack_update(args.out / "download" / UPDATE_NAME)
        print("update: %s (%.1f MB, %d files, code %s, sha256 %s)" % (
            target, target.stat().st_size / 1e6, len(manifest["files"]), manifest["code"], _sha256(target)[:16]))
        print("ไม่มี .env / กุญแจในไฟล์นี้ — ตู้รับเฉพาะเมื่อลายเซ็นตรงกับ GUEST_SYNC_KEY ของตู้")
        if args.publish:
            _site().publish(target, manifest)
        return 0
    kit = args.out / NAME
    if kit.is_symlink() or (kit.exists() and not kit.is_dir()):
        print("%s ไม่ใช่โฟลเดอร์ธรรมดา — ไม่ลบ ไม่สร้างทับ" % kit)
        return 1
    if kit.exists():
        if has_guests(kit):
            print("%s มีข้อมูลแขกอยู่ (data/faces/booth) — ไม่สร้างทับ" % kit)
            return 1
        if not args.force:
            print("%s มีอยู่แล้ว — ใส่ --force เพื่อสร้างใหม่" % kit)
            return 1
        shutil.rmtree(kit)
    kit.mkdir(parents=True)
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    pack_booth(kit)
    pack_python(kit)
    names = pack_packages(kit)
    _readme(kit)
    # The same manifest an update carries: the booth's first update-scan-booth.cmd knows what this kit put there.
    manifest = write_manifest(kit, (ROOT / ".env").read_text(encoding="utf-8"))
    size = sum(p.stat().st_size for p in kit.rglob("*") if p.is_file())
    print("packages: %s" % ", ".join(names))
    print("kit: %s (%.0f MB, code %s)" % (kit, size / 1e6, manifest["code"]))
    if not args.no_zip:
        z = _zip(kit)
        print("zip: %s (%.0f MB, sha256 %s)" % (z, z.stat().st_size / 1e6, _sha256(z)[:16]))
    print(".env ในชุดนี้มี GUEST_SYNC_KEY และ BOOTH_PIN — ก๊อปด้วย USB ไม่ส่งผ่านแชท/คลาวด์")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())
