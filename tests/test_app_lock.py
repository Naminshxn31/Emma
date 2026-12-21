"""The staff code in front of the robot app (owner 7 Dec 2026: "ตั้งรหัสทุกครั้งที่เข้าแอพ กันคนมาใช้เอง ต้องให้พนักงาน
ยืนคุม"; chose "ล็อกทั้งแอป"). AppLock.java is pure Java: it is compiled and run here with the repo's JDK
(.tmp/android-toolchain) when there is one. MainActivity's gates are read from the source, like the other app tests.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "emma-robot-android" / "app"
SRC = APP / "src" / "main" / "java" / "com" / "emma" / "robot" / "control"
MAIN = (SRC / "MainActivity.java").read_text(encoding="utf-8")


def method(source: str, signature: str) -> str:
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[brace:i + 1]
    raise AssertionError(signature)


# ---- the code is never in the repo --------------------------------------------------------------------------------

def test_the_build_puts_only_a_hash_in_the_apk_from_a_property_outside_the_repo():
    gradle = (APP / "build.gradle").read_text(encoding="utf-8")
    assert "project.findProperty('emmaUnlockPin')" in gradle
    assert "MessageDigest.getInstance('SHA-256')" in gradle
    assert "resValue 'string', 'unlock_pin_sha256', unlockPinSha" in gradle
    # review 7 Dec: no code = the build fails unless it asks for no lock; a code the keypad cannot type is refused
    assert "project.findProperty('emmaNoLock') != 'true'" in gradle and "throw new GradleException" in gradle
    assert "unlockPin ==~ /[0-9]{4,12}/" in gradle
    for name in ("gradle.properties", "local.properties"):
        path = ROOT / "apps" / "emma-robot-android" / name
        if path.exists():
            assert "emmaUnlockPin" not in path.read_text(encoding="utf-8"), name


def test_no_digits_of_a_code_sit_in_the_lock_sources():
    for path in (SRC / "AppLock.java", SRC / "MainActivity.java", APP / "build.gradle"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"emmaUnlockPin\s*=\s*\d", text), path.name


# ---- what waits behind the keypad ----------------------------------------------------------------------------------

def test_a_cold_start_loads_emma_only_once_the_code_is_typed():
    create = method(MAIN, "protected void onCreate(Bundle savedInstanceState)")
    assert "emmaFace.start(" not in create, "the page must not load behind the keypad"
    assert "if (!appLock.locked()) startFace();" in create
    assert create.index("appLock = new AppLock(getString(R.string.unlock_pin_sha256));") < create.index(
        "if (!appLock.locked()) startFace();")
    unlock = method(MAIN, "private void unlockApp()")
    assert "if (!faceStarted) startFace();" in unlock
    assert "emmaFace.onUnlocked();" in unlock, "a pause swallowed behind the keypad must not leave her paused"
    face = (SRC / "EmmaFace.java").read_text(encoding="utf-8")
    on_unlocked = method(face, "void onUnlocked()")
    assert on_unlocked.index("pauseSwallowed = false;") < on_unlocked.index("onActivityResume();")


def test_leaving_the_app_locks_it_and_coming_back_resumes_nothing_until_the_code():
    assert "lockApp();" in method(MAIN, "protected void onStop()")
    resume = method(MAIN, "protected void onResume()")
    assert "if (emmaFace != null && !appLocked()) emmaFace.onActivityResume();" in resume
    assert "if (array != null && !operatorVisible && !appLocked()) array.resume();" in resume
    assert "if (emmaFace != null && faceStarted) emmaFace.onNewIntent(intent);" in method(
        MAIN, "protected void onNewIntent(Intent intent)")


def test_behind_the_keypad_no_corner_hold_no_pad_toggle_no_stick_but_b_still_stops():
    touch = method(MAIN, "public boolean dispatchTouchEvent(MotionEvent event)")
    assert touch.index("if (appLocked()) return super.dispatchTouchEvent(event);") < touch.index("trackCornerHold(event);")
    keys = method(MAIN, "public boolean dispatchKeyEvent(KeyEvent event)")
    gate = "if (appLocked() && isGamepadButton(key) && !isStopKey(key)) return true;"
    assert keys.index(gate) < keys.index("KEYCODE_BUTTON_START"), "START+SELECT opens the operator screen"
    assert "return key == KeyEvent.KEYCODE_BUTTON_B;" in method(MAIN, "private static boolean isStopKey(int key)")
    motion = method(MAIN, "public boolean dispatchGenericMotionEvent(MotionEvent event)")
    assert motion.lstrip("{ \n").startswith("if (appLocked()) return true;")


# ---- AppLock itself, run --------------------------------------------------------------------------------------------

HARNESS = r"""
package com.emma.robot.control;
public class AppLockCheck {
    static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
    public static void main(String[] a) {
        String hash = AppLock.sha256("246810");
        check(hash.length() == 64, "hex");
        AppLock none = new AppLock("");
        check(!none.enabled() && !none.locked(), "no code built in = no lock");
        AppLock bad = new AppLock("not-a-hash");
        check(!bad.enabled(), "a malformed hash is no lock, not a lock nobody can open");
        AppLock lock = new AppLock(hash.toUpperCase());
        check(lock.enabled() && lock.locked(), "opens locked");
        check(AppLock.WRONG.equals(lock.tryPin("000000", 0)), "wrong");
        check(lock.locked(), "still locked");
        check(AppLock.OK.equals(lock.tryPin("246810", 0)), "right code");
        check(!lock.locked(), "open");
        lock.lock();
        check(lock.locked(), "left the app = locked again");
        for (int i = 0; i < AppLock.MAX_TRIES - 1; i++) check(AppLock.WRONG.equals(lock.tryPin("1", 1000)), "wrong " + i);
        check(AppLock.WAIT.equals(lock.tryPin("1", 1000)), "fifth wrong = wait");
        check(AppLock.WAIT.equals(lock.tryPin("246810", 1000 + AppLock.WAIT_MS - 1)), "even the right code waits");
        check(lock.locked(), "still locked while waiting");
        check(AppLock.OK.equals(lock.tryPin("246810", 1000 + AppLock.WAIT_MS)), "after the wait");
        check(AppLock.WRONG.equals(new AppLock(hash).tryPin(null, 0)), "nothing typed");
        System.out.println("ok");
    }
}
"""


def _jdk() -> Path | None:
    jdk = ROOT / ".tmp" / "android-toolchain" / "jdk"
    for javac in sorted(jdk.glob("*/bin/javac*")):
        return javac.parent
    found = shutil.which("javac")
    return Path(found).parent if found else None


def test_the_lock_logic_runs(tmp_path):
    bin_dir = _jdk()
    if bin_dir is None:
        pytest.skip("no JDK on this machine: AppLock.java's logic (wrong codes, the wait, re-lock) is NOT checked here")
    pkg = tmp_path / "src" / "com" / "emma" / "robot" / "control"
    pkg.mkdir(parents=True)
    shutil.copy(SRC / "AppLock.java", pkg / "AppLock.java")
    (pkg / "AppLockCheck.java").write_text(HARNESS, encoding="utf-8")
    out = tmp_path / "out"
    javac = next(bin_dir.glob("javac*"))
    java = next(bin_dir.glob("java.exe"), None) or bin_dir / "java"
    # (-encoding: the Thai comments; javac on a Thai/Western Windows reads cp1252/cp874 otherwise -- Gradle sets UTF-8)
    subprocess.run([str(javac), "-encoding", "UTF-8", "-d", str(out), str(pkg / "AppLock.java"),
                    str(pkg / "AppLockCheck.java")],
                   check=True, capture_output=True, timeout=120)
    run = subprocess.run([str(java), "-cp", str(out), "com.emma.robot.control.AppLockCheck"],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0 and run.stdout.strip() == "ok", run.stderr


def test_an_empty_ok_is_no_try():
    """Review 7 Dec: five empty taps on "ตกลง" by anybody started the 30 s wait, again and again."""
    keys = method(MAIN, "private void lockKey(String key)")
    assert keys.index("if (lockTyped.length() == 0) return;") < keys.index("appLock.tryPin(")
