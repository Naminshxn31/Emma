"""scripts/pack_scan_booth.py: the scan booth for another Windows PC (26 Nov 2026).

Building the whole kit takes minutes and ~0.8 GB, so it is not built here; the kit itself was checked by
running it outside the repo (CHANGELOG 26 Nov). These pin the parts that decide what leaves this PC.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("pack_scan_booth", ROOT / "scripts" / "pack_scan_booth.py")
pack = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pack)


def _keys(lines):
    return [line.split("=", 1)[0].strip() for line in lines]


def test_env_keeps_only_what_the_booth_reads():
    text = "\n".join([
        "# a comment",
        "GEMINI_API_KEY=secret-gemini",
        "WS_TOKEN=secret-ws",
        "MIRROR_TOKEN=secret-mirror",
        "EVENT_CONTROL_KEY=secret-event",
        "INVENTORY_SUPABASE_KEY=secret-supabase",
        "ELEVENLABS_API_KEY=secret-11",
        "BOOTH_CONSENT_UNTIL=2027-12-02T00:00:00+07:00   # a note",
        "BOOTH_PIN=1234",
        "BOOTH_SOMETHING_NEW=x",
        "GUEST_SYNC_URL=https://192.168.0.2:8004",
        "GUEST_SYNC_KEY=k",
        "GEMINI_VOICE=Despina",
        "TTS_PROVIDER=local",
        "PROJECT_NAME=Embassy World",
        "ASSISTANT_PROFILE=joke",
        "FACE_MIN_PX=110",
        "FACE_SCAN_PIN=9999",
        "FACE_CAMERA=1",
        "HOST=0.0.0.0",
    ])
    kept = pack.env_lines(text)
    keys = _keys(kept)
    assert keys == ["BOOTH_CONSENT_UNTIL", "BOOTH_PIN", "BOOTH_SOMETHING_NEW", "GUEST_SYNC_URL", "GUEST_SYNC_KEY",
                    "GEMINI_VOICE", "TTS_PROVIDER", "PROJECT_NAME", "ASSISTANT_PROFILE", "FACE_MIN_PX"]
    assert not any("secret" in line for line in kept)
    # Verbatim: an inline comment stays where dotenv reads it as a comment.
    assert "BOOTH_CONSENT_UNTIL=2027-12-02T00:00:00+07:00   # a note" in kept


def test_a_key_never_rides_in_under_a_booth_prefix():
    kept = pack.env_lines("BOOTH_GEMINI_API_KEY=x\nGUEST_SYNC_WS_TOKEN=y\nGUEST_SYNC_KEY=z\n")
    assert _keys(kept) == ["GUEST_SYNC_KEY"]


def test_this_pcs_browser_path_stays_on_this_pc():
    """Review 27 Nov: BOOTH_BROWSER is a path on the PC that packs. On the booth PC a path that is not there does not
    fall back to Chrome/Edge -- the screen opens as a tab that wants F11, on a PC with no keyboard. Left out, the
    booth finds its own browser."""
    kept = pack.env_lines("\n".join([
        r'BOOTH_BROWSER="C:\Users\someone\AppData\Local\Google\Chrome\Application\chrome.exe"',
        "export BOOTH_BROWSER=C:/Program Files/Chromium/chrome.exe",
        "BOOTH_BROWSER=",
        "BOOTH_KIOSK=on",
        "BOOTH_CAMERA_ROTATE=90",                    # the booth's own camera, on purpose (docs 0.1.1): carried
    ]))
    assert _keys(kept) == ["BOOTH_KIOSK", "BOOTH_CAMERA_ROTATE"]
    assert not any("chrome" in line.lower() for line in kept)


def test_the_kit_carries_approved_notices_only(tmp_path, monkeypatch):
    """Review 27 Nov: data/policies/event-guest-v2.draft.txt (words the owner has not approved) rode into the kit."""
    src = tmp_path / "repo"
    policies = src / "data" / "policies"
    policies.mkdir(parents=True)
    for name in ("event-guest-v1.txt", "event-guest-v2.draft.txt", "event-guest-v3.DRAFT.txt", "readme-draft.md"):
        (policies / name).write_text("x", encoding="utf-8")
    monkeypatch.setattr(pack, "ROOT", src)
    kit = tmp_path / "kit"
    pack.pack_policies(kit)
    assert sorted(p.name for p in (kit / "data" / "policies").iterdir()) == ["event-guest-v1.txt", "readme-draft.md"]


def test_packages_are_the_booths_not_the_whole_venv():
    pytest.importorskip("insightface", reason="insightface not installed: the kit's package list is NOT checked")
    names = {pack._norm(d.metadata["Name"]) for d in pack.closure()}
    assert {"insightface", "onnxruntime", "opencv-python", "numpy", "python-dotenv", "onnx"} <= names
    # A requirement of a requirement is in (insightface -> scikit-image -> scipy).
    assert "scipy" in names
    # What the booth never imports: voice rendering, the server, the browser driver.
    assert not names & {"torch", "transformers", "sentence-transformers", "fastapi", "playwright", "google-genai"}


def test_never_rebuilds_over_a_kit_with_guests(tmp_path):
    kit = tmp_path / pack.NAME
    guest = kit / "data" / "faces" / "booth" / "people.json"
    guest.parent.mkdir(parents=True)
    guest.write_text("{}", encoding="utf-8")
    assert pack.has_guests(kit)
    if sys.platform != "win32" or sys.version_info[:2] != (3, 14) or sys.prefix == sys.base_prefix:
        pytest.skip("not the repo's Windows 3.14 venv: main() refuses earlier, the guest guard is NOT reached")
    assert pack.main(["--out", str(tmp_path), "--force", "--no-zip"]) == 1
    assert guest.read_text(encoding="utf-8") == "{}"


def test_an_empty_store_is_not_guests(tmp_path):
    (tmp_path / "data" / "faces" / "booth").mkdir(parents=True)
    assert not pack.has_guests(tmp_path)
    assert not pack.has_guests(tmp_path / "nowhere")


def test_kit_python_ignores_the_booth_pcs_environment():
    lines = pack.PTH.splitlines()
    assert lines == ["Lib", "DLLs", "Lib\\site-packages", "import site"]


@pytest.mark.parametrize("name", ["start-scan-booth.cmd", "check-scan-booth.cmd"])
def test_launchers_use_the_kit_python_when_it_is_there(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert 'set "PY=.venv\\Scripts\\python.exe"' in text
    assert 'if exist "python\\python.exe" set "PY=python\\python.exe"' in text
    calls = [line for line in text.splitlines() if line.strip().lower().startswith("call ")]
    assert calls and all('"%PY%"' in line for line in calls)
    assert ".venv\\Scripts\\python.exe\" scripts" not in text
    # A ")" in an echo inside the "not found" block closes the block early (it nearly shipped, 26 Nov).
    lines = text.splitlines()
    start = lines.index('if not exist "%PY%" (')
    end = lines.index(")", start)
    assert not any(c in line for line in lines[start + 1:end] for c in "()")


def test_the_kit_carries_the_souvenir_photo_and_the_staff_register():
    """27 Nov: the photo's frames are drawn with Pillow from data/booth/frames/ (with the font its date is drawn in),
    /staff serves client/booth-admin.html, and both pages wear the check-in kiosk's theme from
    client/assets/booth-theme/ -- a kit without them opens a booth whose photo step and register 404, in the
    browser's fallback type on a bare background."""
    assert "pillow" in pack.ROOTS
    source = (ROOT / "scripts" / "pack_scan_booth.py").read_text(encoding="utf-8")
    assert '"client/booth-admin.html"' in source
    assert '_copy_tree(ROOT / "data" / "booth" / "frames", kit / "data" / "booth" / "frames")' in source
    assert (ROOT / "data" / "booth" / "frames" / "frames.json").is_file()
    assert ('_copy_tree(ROOT / "client" / "assets" / "booth-theme", kit / "client" / "assets" / "booth-theme")'
            in source)
    spec = importlib.util.spec_from_file_location("booth_app_pack_theme", ROOT / "scripts" / "booth_app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    for rel in app.THEME_FILES:                     # every file the booth serves is in the folder the kit copies
        if rel.startswith(pack.THEME_FONT_PREFIX):
            continue                                # licensed, gitignored: checked by the pack itself (below)
        assert (ROOT / "client" / "assets" / "booth-theme" / rel).is_file(), rel
    assert "    check_theme_fonts()" in source           # and the pack stops without them, before anything is copied


def _faces(where: Path, names=("Regular", "Medium", "SemiBold", "Bold"), head=b"OTTO"):
    (where / "fonts").mkdir(parents=True, exist_ok=True)
    for n in names:
        (where / "fonts" / ("Kantalad-%s.otf" % n)).write_bytes(head + b"\0" * 64)


THEME = {"fonts/Kantalad-%s.otf" % n: "font/otf" for n in ("Regular", "Medium", "SemiBold", "Bold")}
THEME.update({"img/earth.jpg": "image/jpeg"})


def test_the_kit_will_not_be_packed_without_the_booths_type(tmp_path):
    """27 Nov: the booth's type is Kantalad (owner: "ฟ้อนก็เอา kantalad"), licensed and gitignored -- a fresh checkout
    has none of it, and a kit packed there opened every screen in Segoe UI with no word of why. Every face booth_app
    serves must be here as a real OpenType font (CFF: "OTTO"), or the pack stops and says how to fix it."""
    _faces(tmp_path)
    assert pack.theme_font_problems(THEME, tmp_path) == []
    (tmp_path / "fonts" / "Kantalad-Bold.otf").unlink()
    assert pack.theme_font_problems(THEME, tmp_path) == ["fonts/Kantalad-Bold.otf: missing"]
    (tmp_path / "fonts" / "Kantalad-Bold.otf").write_bytes(b"wOF2" + b"\0" * 64)      # a web font renamed .otf
    assert pack.theme_font_problems(THEME, tmp_path) == ["fonts/Kantalad-Bold.otf: not an OpenType font"]
    (tmp_path / "fonts" / "Kantalad-Bold.otf").write_bytes(b"")                     # an empty copy
    assert pack.theme_font_problems(THEME, tmp_path) == ["fonts/Kantalad-Bold.otf: not an OpenType font"]


def test_the_pack_stops_before_copying_when_a_face_is_missing(tmp_path):
    """check_theme_fonts against a copy of the repo's own booth_app list: the real list, a folder without one face."""
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "booth_app.py").write_text(
        "THEME_FILES = %r\n" % (dict(THEME),), encoding="utf-8")
    theme = root / "client" / "assets" / "booth-theme"
    _faces(theme, names=("Regular", "Medium", "SemiBold"))
    with pytest.raises(SystemExit) as stop:
        pack.check_theme_fonts(root)
    assert "Kantalad-Bold.otf: missing" in str(stop.value) and "ceremony-show/fonts" in str(stop.value)
    _faces(theme)
    pack.check_theme_fonts(root)                    # all four: no stop
    # A list with no Kantalad at all (somebody took the type off the booth) is a stop too, not a quiet pass.
    (root / "scripts" / "booth_app.py").write_text("THEME_FILES = {'img/earth.jpg': 'image/jpeg'}\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        pack.check_theme_fonts(root)


def test_the_repos_booth_app_lists_the_four_faces_the_pack_checks():
    spec = importlib.util.spec_from_file_location("booth_app_pack_faces", ROOT / "scripts" / "booth_app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    assert sorted(r for r in app.THEME_FILES if r.startswith(pack.THEME_FONT_PREFIX)) == sorted(
        r for r in THEME if r.startswith("fonts/"))
    # Where this PC has the licensed files, they are what the ceremony film uses (the same four faces, the same bytes).
    film = ROOT / "client" / "assets" / "ceremony-show" / "fonts"
    for rel in (r for r in THEME if r.startswith("fonts/")):
        here, there = ROOT / "client" / "assets" / "booth-theme" / rel, film / rel.split("/", 1)[1]
        if here.is_file() and there.is_file():
            assert here.read_bytes() == there.read_bytes(), rel


def test_pillow_is_in_the_kits_packages():
    pytest.importorskip("insightface", reason="insightface not installed: the kit's package list is NOT checked")
    names = {pack._norm(d.metadata["Name"]) for d in pack.closure()}
    assert "pillow" in names


def test_the_kits_readme_has_windows_line_ends_once(tmp_path):
    """Found 27 Nov in the kit built that day: every line of อ่านก่อน.txt ended CR CR LF ("\r\n" handed to write_text,
    which translates "\n" again on Windows), so Notepad showed it double-spaced."""
    kit = tmp_path / pack.NAME
    kit.mkdir()
    (kit / ".env").write_text("GUEST_SYNC_URL=https://192.0.2.7:8004\nBOOTH_RETURN_URL=https://kiosk.example/kiosk\n",
                              encoding="utf-8")
    pack._readme(kit)
    raw = (kit / "อ่านก่อน.txt").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                       # the BOM Notepad reads as UTF-8
    assert b"\r\r" not in raw and raw.count(b"\r\n") == raw.count(b"\n") > 10
    text = raw.decode("utf-8-sig")
    assert "https://192.0.2.7:8004" in text and "https://kiosk.example/kiosk" in text
