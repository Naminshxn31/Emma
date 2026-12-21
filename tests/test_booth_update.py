"""scripts/booth_update.py + pack_scan_booth.py --update (owner 28 Nov 2026: "ทำไมต้อง copy ทุกครั้งที่แก้ไม่มีวิธีอื่นหรอ").

The booth PC gets a few-MB signed zip instead of the 447 MB kit; update-scan-booth.cmd replaces the code. What these pin:
the booth's own files (.env, guests, the screen's sign-in, python, the model) are never written, whatever the zip says;
a zip that is not signed with the booth's key, or was changed on the way, or needs a runtime the booth lacks, changes
nothing; a failure part-way puts everything back; `undo` is the exact way back.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import platform
import socket
import sys
import zipfile
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("booth_update", ROOT / "scripts" / "booth_update.py")
upd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(upd)
_pspec = importlib.util.spec_from_file_location("pack_scan_booth_for_update", ROOT / "scripts" / "pack_scan_booth.py")
pack = importlib.util.module_from_spec(_pspec)
_pspec.loader.exec_module(pack)

KEY = "test-guest-sync-key-0123456789abcdef"
OWN = {                                     # the booth PC's own: no update may write these
    ".env": ("GUEST_SYNC_KEY=%s\nBOOTH_PIN=4321\nGUEST_SYNC_URL=https://192.0.2.7:8004\n" % KEY).encode(),
    "data/faces/booth/people.json": b'{"guest": "someone"}',
    "data/faces/booth/outbox/0001.json": b"{}",
    "data/booth-screen/booth-camera.json": b'{"rotate": 90}',
    "python/python.exe": b"MZ not really",
    "data/faces/models/auraface/glintr100.onnx": b"model bytes",
}


def _runtime(**over):
    rt = {"python": platform.python_version(),
          "packages": {"python-dotenv": metadata.version("python-dotenv")},
          "models": {"data/faces/models/auraface/glintr100.onnx": len(OWN["data/faces/models/auraface/glintr100.onnx"])}}
    rt.update(over)
    return rt


def _write(root: Path, files: dict) -> None:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _kit(tmp: Path, code: dict, *, manifest_built: str | None = None, env: bytes | None = None) -> Path:
    kit = tmp / "emma-scan-booth"
    _write(kit, dict(OWN, **code))
    if env is not None:
        (kit / ".env").write_bytes(env)
    if manifest_built:
        m = upd.build_manifest(kit, built=manifest_built, commit="old", runtime=_runtime(), guest_key=KEY)
        (kit / upd.MANIFEST).write_text(json.dumps(m), encoding="utf-8")
    return kit


def _update(tmp: Path, code: dict, *, built="2026-11-28T15:00:00+07:00", key=KEY, runtime=None,
            name="emma-scan-booth-update.zip", where: Path | None = None, manifest=None, swap: dict | None = None):
    """A signed update zip as pack_scan_booth --update makes it: emma-scan-booth/<rel> + kit-version.json.
    `swap` replaces member bytes AFTER signing (changed on the way)."""
    stage = tmp / ("stage-%d" % len(list(tmp.glob("stage-*"))))
    _write(stage, code)
    if manifest is None:
        manifest = upd.build_manifest(stage, built=built, commit="new", runtime=runtime or _runtime(), guest_key=key)
    target = (where or tmp) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as z:
        for rel, data in code.items():
            z.writestr("emma-scan-booth/%s" % rel, (swap or {}).get(rel, data))
        z.writestr("emma-scan-booth/%s" % upd.MANIFEST, json.dumps(manifest, ensure_ascii=False))
    return target, manifest


def _tree(kit: Path) -> dict:
    """The kit's files, its backups and the updater's own bookkeeping (what `undo` holds, the downloads waiting --
    booth_run.py, 8 Dec) left out."""
    return {p.relative_to(kit).as_posix(): p.read_bytes() for p in sorted(kit.rglob("*"))
            if p.is_file() and not {upd.BACKUP, upd.PENDING, upd.HOLD, upd.INBOX} & set(p.relative_to(kit).parts)}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def port():
    return _free_port()


@pytest.fixture(autouse=True)
def _no_real_downloads(monkeypatch, tmp_path):
    """Never this PC's own Downloads folder (it may hold a real update)."""
    monkeypatch.setattr(upd, "downloads_dir", lambda: None)


OLD_CODE = {"app/booth.py": b"old booth", "app/gone.py": b"a module the new version dropped",
            "client/booth.html": b"<html>same</html>", "scripts/booth_app.py": b"old app"}
NEW_CODE = {"app/booth.py": b"new booth", "client/booth.html": b"<html>same</html>", "scripts/booth_app.py": b"old app",
            "app/added.py": b"a new module", "scripts/booth_update.py": b"the updater", "อ่านก่อน.txt": "ใหม่".encode()}


def test_an_update_replaces_the_code_and_never_the_booths_own_files(tmp_path, port):
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    before = _tree(kit)
    zp, new = _update(tmp_path, NEW_CODE)
    assert upd.run(kit, str(zp), port=port) == 0
    after = _tree(kit)
    for rel, data in NEW_CODE.items():
        assert after[rel] == data, rel
    assert "app/gone.py" not in after                      # the last version's file the new one no longer ships
    for rel, data in OWN.items():
        assert after[rel] == data, rel                     # .env, guests, outbox, the screen, python, the model
    assert json.loads(after[upd.MANIFEST]) == new
    # The exact way back.
    assert upd.run(kit, "undo", port=port) == 0
    assert _tree(kit) == before
    assert not (kit / upd.BACKUP).exists()
    with pytest.raises(upd.Refused):
        upd.run(kit, "undo", port=port)                    # nothing left to undo
    assert _tree(kit) == before


def test_the_first_update_of_a_kit_without_a_manifest_removes_nothing(tmp_path, port):
    """Kits packed before 28 Nov carry no kit-version.json: nothing says which files were the code's, so none goes."""
    kit = _kit(tmp_path, OLD_CODE)
    zp, _ = _update(tmp_path, NEW_CODE)
    assert upd.run(kit, str(zp), port=port) == 0
    assert (kit / "app" / "gone.py").read_bytes() == OLD_CODE["app/gone.py"]
    assert upd.run(kit, "undo", port=port) == 0
    assert not (kit / upd.MANIFEST).exists()


@pytest.mark.skipif(sys.platform != "win32", reason="case-blind paths are Windows': NOT checked on this OS")
def test_a_file_renamed_only_in_case_is_not_removed_after_it_is_written(tmp_path, port):
    """The last version shipped app/Booth.py, this one app/booth.py: on Windows the same file. Removing "what the new
    version no longer ships" by exact name would delete the file it just wrote."""
    kit = _kit(tmp_path, {"app/Booth.py": b"old"}, manifest_built="2026-11-27T22:51:00+07:00")
    zp, _ = _update(tmp_path, {"app/booth.py": b"new"})
    assert upd.run(kit, str(zp), port=port) == 0
    assert (kit / "app" / "booth.py").read_bytes() == b"new"


@pytest.mark.parametrize("how", ["another key", "member changed", "manifest changed"])
def test_a_zip_not_signed_for_this_booth_or_changed_on_the_way_changes_nothing(tmp_path, port, how):
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    before = _tree(kit)
    if how == "another key":
        zp, _ = _update(tmp_path, NEW_CODE, key="somebody-elses-key-000000000000")
    elif how == "member changed":
        zp, _ = _update(tmp_path, NEW_CODE, swap={"app/booth.py": b"import os; os.system('evil')"})
    else:
        stage_m = upd.build_manifest(_kit(tmp_path / "x", NEW_CODE), built="2026-11-28T15:00:00+07:00", commit="n",
                                     runtime=_runtime(), guest_key=KEY)
        stage_m["files"]["app/booth.py"] = hashlib.sha256(b"evil").hexdigest()      # not re-signed
        zp, _ = _update(tmp_path, dict(NEW_CODE, **{"app/booth.py": b"evil"}), manifest=stage_m)
    with pytest.raises(upd.Refused):
        upd.run(kit, str(zp), port=port)
    assert _tree(kit) == before
    assert not (kit / upd.BACKUP).exists()


@pytest.mark.parametrize("rel", [".env", ".ENV", "data/faces/booth/people.json", "data/booth-screen/booth-camera.json",
                                 "python/python.exe", "data/faces/models/auraface/glintr100.onnx"])
def test_even_a_signed_manifest_cannot_write_the_booths_own_files(tmp_path, port, rel):
    kit = _kit(tmp_path, OLD_CODE)
    before = _tree(kit)
    files = dict(NEW_CODE, **{rel: b"overwritten"})
    m = upd.sign({"kind": upd.KIT_NAME, "format": upd.FORMAT, "built": "2026-11-28T15:00:00+07:00", "commit": "n",
                  "code": "x", "runtime": _runtime(),
                  "files": {r: hashlib.sha256(d).hexdigest() for r, d in files.items()}}, KEY)
    zp, _ = _update(tmp_path, files, manifest=m)
    with pytest.raises(upd.Refused):
        upd.run(kit, str(zp), port=port)
    assert _tree(kit) == before


@pytest.mark.parametrize("rel, managed", [
    ("app/booth.py", True), ("APP/booth.py", True), ("scripts/booth_update.py", True),
    ("client/assets/booth-theme/fonts/Kantalad-Bold.otf", True), ("data/faces/voice/a.wav", True),
    ("data/booth/frames/frames.json", True), ("data/policies/event-guest-v1.txt", True),
    ("data/registry/source_registry.json", True), ("data/projects/embassy_world/project.json", True),
    ("อ่านก่อน.txt", True), ("certs/lan-cert.pem", True), ("update-scan-booth.cmd", True),
    (".env", False), (".ENV", False), (".env.nokeys", False), ("python/python.exe", False),
    ("data/faces/booth/people.json", False), ("data/faces/models/auraface/glintr100.onnx", False),
    ("data/booth-screen/booth-camera.json", False), ("data/booth/photos/x.jpg", False), ("certs/lan-key.pem", False),
    ("kit-version.json", False), ("../x.py", False), ("app/../.env", False), ("/app/x.py", False),
    ("C:/app/x.py", False), ("app\\x.py", False), ("app/x.py:stream", False), ("app/x.py.", False),
    ("app/x.py ", False), ("app/nul.py", False), ("app/CON", False), ("", False), (None, False),
])
def test_what_an_update_may_touch(rel, managed):
    assert upd.is_managed(rel) is managed


@pytest.mark.parametrize("what", ["package", "python", "model"])
def test_an_update_the_booths_runtime_cannot_run_changes_nothing(tmp_path, port, what, capsys):
    kit = _kit(tmp_path, OLD_CODE)
    before = _tree(kit)
    runtime = {"package": _runtime(packages={"python-dotenv": "0.0.1"}),
               "python": _runtime(python="3.99.0"),
               "model": _runtime(models={"data/faces/models/auraface/glintr100.onnx": 999})}[what]
    zp, _ = _update(tmp_path, NEW_CODE, runtime=runtime)
    with pytest.raises(upd.Refused) as why:
        upd.run(kit, str(zp), port=port)
    assert "ชุดเต็ม" in str(why.value)
    assert _tree(kit) == before


def test_not_while_the_booth_is_running(tmp_path):
    kit = _kit(tmp_path, OLD_CODE)
    before = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    with socket.socket() as booth:
        booth.bind(("127.0.0.1", 0))
        booth.listen()
        with pytest.raises(upd.Refused) as why:
            upd.run(kit, str(zp), port=booth.getsockname()[1])
    assert "Scan booth" in str(why.value)
    assert _tree(kit) == before


def test_an_older_zip_is_refused_and_the_same_one_twice_changes_nothing(tmp_path, port):
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-28T15:00:00+07:00")
    old_zip, _ = _update(tmp_path, NEW_CODE, built="2026-11-28T09:00:00+07:00", name="older.zip")
    with pytest.raises(upd.Refused) as why:
        upd.run(kit, str(old_zip), port=port)
    assert "undo" in str(why.value)
    zp, _ = _update(tmp_path, NEW_CODE, built="2026-11-28T16:00:00+07:00")
    assert upd.run(kit, str(zp), port=port) == 0
    applied = _tree(kit)
    assert upd.run(kit, str(zp), port=port) == 3
    assert _tree(kit) == applied


def test_a_failure_part_way_puts_everything_back(tmp_path, port, monkeypatch):
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    before = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    real, calls = upd._put, []

    def flaky(dst, data):
        calls.append(dst)
        if len(calls) == 2:                                 # the second file of the update: the disk is full, say
            raise OSError("disk full")
        real(dst, data)

    monkeypatch.setattr(upd, "_put", flaky)
    with pytest.raises(OSError):
        upd.run(kit, str(zp), port=port)
    assert _tree(kit) == before
    assert not (kit / upd.BACKUP).exists()


def test_without_a_named_zip_the_newest_signed_one_in_downloads_is_used(tmp_path, port, monkeypatch, capsys):
    kit = _kit(tmp_path, OLD_CODE)
    dl = tmp_path / "Downloads"
    _update(tmp_path, dict(NEW_CODE, **{"app/booth.py": b"older"}), built="2026-11-28T10:00:00+07:00", where=dl)
    _, newest = _update(tmp_path, NEW_CODE, built="2026-11-28T15:00:00+07:00", where=dl,
                        name="emma-scan-booth-update (1).zip")
    with zipfile.ZipFile(dl / "emma-scan-booth-update (2).zip", "w") as z:   # the 27 Nov full kit: no manifest
        z.writestr("emma-scan-booth/app/booth.py", b"full kit")
    (dl / "emma-scan-booth-update (3).zip").write_bytes(b"PK half a download")
    _update(tmp_path, NEW_CODE, built="2026-11-29T00:00:00+07:00", where=dl, key="another-booths-key-0000000000",
            name="emma-scan-booth-update (4).zip")
    monkeypatch.setattr(upd, "downloads_dir", lambda: dl)
    assert upd.run(kit, None, port=port) == 0
    assert json.loads((kit / upd.MANIFEST).read_text(encoding="utf-8"))["sig"] == newest["sig"]
    assert (kit / "app" / "booth.py").read_bytes() == b"new booth"
    out = capsys.readouterr().out
    assert out.count("ข้าม") == 3


def test_nothing_found_says_where_it_looked(tmp_path, port, monkeypatch):
    kit = _kit(tmp_path, OLD_CODE)
    monkeypatch.setattr(upd, "downloads_dir", lambda: tmp_path / "Downloads")
    with pytest.raises(upd.Refused) as why:
        upd.run(kit, None, port=port)
    assert "Downloads" in str(why.value)


def test_no_key_on_the_booth_no_update(tmp_path, port):
    kit = _kit(tmp_path, OLD_CODE, env=b"BOOTH_PIN=4321\n")
    before = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    with pytest.raises(upd.Refused):
        upd.run(kit, str(zp), port=port)
    assert _tree(kit) == before


def test_never_a_git_checkout(tmp_path, port):
    kit = _kit(tmp_path, OLD_CODE)
    (kit / ".git").mkdir()
    before = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    with pytest.raises(upd.Refused):
        upd.run(kit, str(zp), port=port)
    assert _tree(kit) == before


def test_the_repo_itself_refuses_to_run_it(capsys):
    """Run from the repo (not a kit's python): it stops before anything else."""
    assert upd.main([]) == 1
    assert "update-scan-booth.cmd" in capsys.readouterr().out


def test_signature_is_bound_to_the_key_and_every_field():
    m = upd.sign({"kind": upd.KIT_NAME, "format": 1, "built": "2026-11-28T15:00:00+07:00", "files": {}, "runtime": {}},
                 KEY)
    assert upd.verify(m, KEY)
    assert not upd.verify(m, KEY + "x")
    assert not upd.verify(dict(m, built="2026-11-29T15:00:00+07:00"), KEY)
    assert not upd.verify(m, "")
    with pytest.raises(ValueError):
        upd.sign({}, "")


# --- the launcher and the pack side -------------------------------------------------------------------------------

def test_the_update_launcher():
    text = (ROOT / "update-scan-booth.cmd").read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines()]
    start = lines.index('if not exist "python\\python.exe" (')
    end = lines.index(")", start)
    assert not any(c in line for line in lines[start + 1:end] for c in "()")
    assert "update-scan-booth.cmd" in pack.CMD_FILES
    # The update replaces this file while cmd.exe runs it (review 28 Nov: cmd went on reading the NEW file at the old
    # position, ran half a line and skipped the check). Everything from the updater on is one block -- read whole
    # before it runs -- and no path out of it reads on: every exit inside it, and nothing after it.
    call = lines.index('"python\\python.exe" scripts\\booth_update.py "%UPDATE_ARG%"')
    assert lines[call - 1] == "("
    body = [line for line in lines[call:] if line and not line.lower().startswith("rem ")]
    assert body[-1] == ")" and body[-2] == "exit /b 0"
    assert not any(line.lower().startswith(("goto", "call ", ":")) for line in body)
    # "if errorlevel N" is "N or more": 3 (nothing to change) must be asked before 1 (refused).
    assert body.index("if errorlevel 3 (") < body.index("if errorlevel 1 (")
    # Echo lines in the block carry no bracket that would close it early.
    assert not any(c in line for line in body if line.lower().startswith("echo") for c in "()")
    # The argument is made full before "cd" (a relative path is the caller's), "undo" passes as it is, and it is
    # quoted, not %* (a dropped "a&b.zip" would split the line).
    assert lines.index('if not "%~1"=="" if /i not "%~1"=="undo" set "UPDATE_ARG=%~f1"') < lines.index('cd /d "%~dp0"')
    assert "%*" not in text


@pytest.mark.parametrize("name", ["start-scan-booth.cmd", "check-scan-booth.cmd"])
def test_the_other_launchers_never_read_on_after_their_last_pause(name):
    """A window left at its last "Press any key" while an update replaces the file: after the key cmd would read the
    NEW file from the old position. One line, parsed whole: it ends there. start-scan-booth.cmd (8 Dec): from
    scripts/booth_run.py on -- the program that may replace this very file while the booth runs -- one ( ... ) block,
    read whole before it runs, that ends in "exit /b": nothing after it is read."""
    lines = [line.strip() for line in (ROOT / name).read_text(encoding="utf-8").splitlines() if line.strip()]
    if name == "start-scan-booth.cmd":
        block = lines[len(lines) - 1 - lines[::-1].index("("):]
        assert block[1] == r'call "%PY%" scripts\booth_run.py'
        assert block[-1] == ")" and block[-2] == "exit /b 0"
        assert not any(line.lower().startswith(("goto", ":")) for line in block)
        assert not any(c in line for line in block[1:-1] if line.lower().startswith("echo") for c in "()")
    else:
        assert lines[-1] == "pause & exit /b 0"
    assert (ROOT / name).read_bytes().count(b"\r\n") == (ROOT / name).read_bytes().count(b"\n")


def test_a_failed_update_keeps_the_way_back_from_the_one_before(tmp_path, port, monkeypatch):
    """Review 28 Nov: A -> B fine, B is the bad one, C fails part-way -> back at B, and `undo` must still reach A."""
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    at_a = _tree(kit)
    zb, _ = _update(tmp_path, NEW_CODE, built="2026-11-28T10:00:00+07:00", name="b.zip")
    assert upd.run(kit, str(zb), port=port) == 0
    at_b = _tree(kit)
    zc, _ = _update(tmp_path, dict(NEW_CODE, **{"app/booth.py": b"version c", "app/c.py": b"c"}),
                    built="2026-11-28T11:00:00+07:00", name="c.zip")
    real, calls = upd._put, []

    def flaky(dst, data):
        calls.append(dst)
        if len(calls) == 2:
            raise OSError("locked by the antivirus")
        real(dst, data)

    monkeypatch.setattr(upd, "_put", flaky)
    with pytest.raises(OSError):
        upd.run(kit, str(zc), port=port)
    monkeypatch.setattr(upd, "_put", real)
    assert _tree(kit) == at_b
    assert not (kit / upd.PENDING).exists()
    assert upd.run(kit, "undo", port=port) == 0
    assert _tree(kit) == at_a


def _cut_off(monkeypatch, at: int):
    """The process dies at the `at`-th file write (window closed, power out): no restore runs."""
    real, calls = upd._put, []

    def dies(dst, data):
        calls.append(dst)
        if len(calls) == at:
            raise KeyboardInterrupt("the window was closed")
        real(dst, data)

    monkeypatch.setattr(upd, "_put", dies)
    monkeypatch.setattr(upd, "restore", lambda *a, **k: (_ for _ in ()).throw(SystemExit("dead")))
    return real


def test_an_update_cut_off_part_way_is_taken_back_by_the_next_run(tmp_path, port, monkeypatch, capsys):
    """Review 28 Nov: a re-run over a half-written kit backed up the half-written files as "the old version", so
    `undo` afterwards left files of the new version under the old one's manifest."""
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    at_a = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    real_put, real_restore = upd._put, upd.restore
    _cut_off(monkeypatch, at=3)
    with pytest.raises(SystemExit):
        upd.run(kit, str(zp), port=port)
    monkeypatch.setattr(upd, "_put", real_put)
    monkeypatch.setattr(upd, "restore", real_restore)
    assert _tree(kit) != at_a and (kit / upd.PENDING).exists()          # half-written, as a dead process leaves it
    assert upd.run(kit, str(zp), port=port) == 0
    assert "ไม่เสร็จ" in capsys.readouterr().out
    assert upd.run(kit, "undo", port=port) == 0
    assert _tree(kit) == at_a


def test_undo_after_a_cut_off_update_goes_back_one_version_not_two(tmp_path, port, monkeypatch):
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    zb, _ = _update(tmp_path, NEW_CODE, built="2026-11-28T10:00:00+07:00", name="b.zip")
    assert upd.run(kit, str(zb), port=port) == 0
    at_b = _tree(kit)
    zc, _ = _update(tmp_path, dict(NEW_CODE, **{"app/booth.py": b"version c"}), built="2026-11-28T11:00:00+07:00",
                    name="c.zip")
    real_put, real_restore = upd._put, upd.restore
    _cut_off(monkeypatch, at=1)
    with pytest.raises(SystemExit):
        upd.run(kit, str(zc), port=port)
    monkeypatch.setattr(upd, "_put", real_put)
    monkeypatch.setattr(upd, "restore", real_restore)
    assert upd.run(kit, "UNDO", port=port) == 0                          # any case
    assert _tree(kit) == at_b


def test_an_update_whose_only_unfinished_step_was_the_swap_counts_as_done(tmp_path, port, monkeypatch):
    kit = _kit(tmp_path, OLD_CODE, manifest_built="2026-11-27T22:51:00+07:00")
    at_a = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    monkeypatch.setattr(upd, "_promote", lambda kit: (_ for _ in ()).throw(KeyboardInterrupt("closed")))
    with pytest.raises(KeyboardInterrupt):
        upd.run(kit, str(zp), port=port)
    monkeypatch.undo()
    monkeypatch.setattr(upd, "downloads_dir", lambda: None)
    applied = _tree(kit)
    assert json.loads(applied[upd.MANIFEST])["code"] != json.loads(at_a[upd.MANIFEST])["code"]
    assert upd.run(kit, str(zp), port=port) == 3                         # finished: nothing to redo
    assert _tree(kit) == applied
    assert upd.run(kit, "undo", port=port) == 0
    assert _tree(kit) == at_a


@pytest.mark.parametrize("damage", ["deflate", "encrypted"])
def test_one_damaged_zip_in_downloads_does_not_stop_the_good_one(tmp_path, port, monkeypatch, damage):
    """Review 28 Nov: a damaged compressed manifest (zlib.error) or an "encrypted" flag (RuntimeError) beside a valid
    update crashed the run."""
    kit = _kit(tmp_path, OLD_CODE)
    dl = tmp_path / "Downloads"
    _update(tmp_path, NEW_CODE, where=dl)
    bad = dl / "emma-scan-booth-update (1).zip"
    noise = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(100))      # does not compress away
    with zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("emma-scan-booth/%s" % upd.MANIFEST, json.dumps({"x": noise}))
    with zipfile.ZipFile(bad) as z:
        size = z.getinfo("emma-scan-booth/%s" % upd.MANIFEST).compress_size
    assert size > 100
    raw = bytearray(bad.read_bytes())
    if damage == "deflate":
        at = raw.index(b"PK\x03\x04") + 30 + len("emma-scan-booth/%s" % upd.MANIFEST)
        raw[at:at + 40] = b"\xff" * 40                                 # inside the compressed data only
    else:
        for sig in (b"PK\x03\x04", b"PK\x01\x02"):                  # general-purpose flag bit 0 in both headers
            i = raw.index(sig)
            off = i + (6 if sig == b"PK\x03\x04" else 8)
            raw[off] |= 1
    bad.write_bytes(bytes(raw))
    monkeypatch.setattr(upd, "downloads_dir", lambda: dl)
    assert upd.run(kit, None, port=port) == 0
    assert (kit / "app" / "booth.py").read_bytes() == b"new booth"


@pytest.mark.parametrize("limit", ["MAX_MANIFEST", "MAX_MEMBER"])
def test_an_oversized_member_is_refused_before_it_is_read(tmp_path, port, monkeypatch, limit):
    """A member that inflates past the limit is a zip built to fill the memory (read before any hash can say so)."""
    kit = _kit(tmp_path, OLD_CODE)
    before = _tree(kit)
    zp, _ = _update(tmp_path, NEW_CODE)
    monkeypatch.setattr(upd, limit, 5)
    with pytest.raises(upd.Refused) as why:
        upd.run(kit, str(zp), port=port)
    assert "ใหญ่ผิดปกติ" in str(why.value)
    assert _tree(kit) == before


def test_a_kit_run_by_another_python_is_refused(tmp_path, monkeypatch, capsys):
    """The runtime check measures the interpreter running the updater: a kit's updater run by any other Python
    (this venv, a Python the booth PC happens to have) stops before anything else."""
    kit = _kit(tmp_path, OLD_CODE)
    monkeypatch.setattr(upd, "ROOT", kit)
    before = _tree(kit)
    assert upd.main([]) == 1
    assert "update-scan-booth.cmd" in capsys.readouterr().out
    assert _tree(kit) == before


def test_every_file_the_pack_copies_is_one_the_update_may_write():
    """pack_code's list and booth_update's MANAGED_* are two lists: a file in the first and not the second would be in
    the full kit but never reach a booth by update (pack_update also stops on it, at build time)."""
    for rel in ("scripts/booth_app.py", "scripts/booth_update.py", "client/booth.html", "client/booth-admin.html",
                "data/registry/source_registry.json", "certs/lan-cert.pem", "อ่านก่อน.txt", *pack.CMD_FILES):
        assert upd.is_managed(rel), rel
    for path in (ROOT / "app").rglob("*.py"):
        assert upd.is_managed(path.relative_to(ROOT).as_posix())
    for folder in ("client/assets/booth-theme", "data/booth/frames", "data/policies"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file():
                assert upd.is_managed(path.relative_to(ROOT).as_posix()), path


def test_secret_problems_finds_what_must_not_ride_along(tmp_path):
    env = "GUEST_SYNC_KEY=%s\nGEMINI_API_KEY=AIzaSyFAKEFAKEFAKEFAKEFAKE\nBOOTH_PIN=4321\nGUEST_SYNC_URL=https://x\n" % KEY
    stage = tmp_path / "stage"
    _write(stage, {"app/ok.py": b"print('hello 4321')", "app/leak.py": ("K = '%s'" % KEY).encode(),
                   "client/x.html": b"AIzaSyFAKEFAKEFAKEFAKEFAKE", ".env.nokeys": b"",
                   "certs/lan-cert.pem": b"-----BEGIN PRIVATE KEY-----\n"})
    problems = pack.secret_problems(stage, env)
    assert sorted(problems) == sorted([".env.nokeys: a .env", "app/leak.py: the value of GUEST_SYNC_KEY",
                                       "certs/lan-cert.pem: a private key",
                                       "client/x.html: the value of GEMINI_API_KEY"])


def test_the_real_update_zip_has_no_secret_and_this_booths_key_opens_it(tmp_path):
    """pack_update on this PC's repo: a real zip, checked as the booth checks it."""
    env_file = ROOT / ".env"
    if sys.platform != "win32" or not env_file.is_file():
        pytest.skip("no .env / not Windows: the real update zip is NOT built or checked here")
    key = pack._env_values(env_file.read_text(encoding="utf-8")).get("GUEST_SYNC_KEY", "").strip()
    if not key:
        pytest.skip("no GUEST_SYNC_KEY in this PC's .env: the real update zip is NOT built or checked here")
    try:
        target, manifest = pack.pack_update(tmp_path / "emma-scan-booth-update.zip")
    except SystemExit as stop:                               # the licensed type or the model missing on this PC
        pytest.skip("pack_update stopped (%s): the real update zip is NOT checked here" % stop)
    with zipfile.ZipFile(target) as z:
        names = z.namelist()
        assert all(n.startswith("emma-scan-booth/") for n in names)
        rels = [n.split("/", 1)[1] for n in names]
        assert not [r for r in rels if r != upd.MANIFEST and not upd.is_managed(r)]
        assert not [r for r in rels if r.lower().split("/")[-1].startswith(".env")]
        for name in names:
            assert key.encode("utf-8") not in z.read(name), name
        assert upd.read_manifest(z, key) == manifest
        assert {"scripts/booth_update.py", "update-scan-booth.cmd", "scripts/booth_app.py"} <= set(manifest["files"])
        assert b"\r\n" in z.read("emma-scan-booth/update-scan-booth.cmd")
        assert set(manifest["runtime"]["models"]) and all(
            m.startswith("data/faces/models/") for m in manifest["runtime"]["models"])
    assert target.stat().st_size < 20e6
    # Nothing but the zip lands where the link serves (no staging folder, no .part).
    assert [p.name for p in tmp_path.iterdir()] == ["emma-scan-booth-update.zip"]
