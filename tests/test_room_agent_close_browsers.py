"""Opening Emma's screen closes the browsers the staff play music in (owner 29 Nov 2026, the hall laptop: Edge / Chrome
music played on under her screen -- the keeper never mutes her kind of browser -- "อยากให้ปิดเวลากดเปิดจอใหญ่ในลิ้งของเรา").
app/room_agent.py `_close_browsers`: every process of CLOSE_BROWSERS that is not hers (her profile, or under it) AND
began before the open; off unless the machine's .env names the browsers (review 29 Nov); only once her window started.

No test here names chrome or msedge to a running script: on a developer's PC those are their own browser (conftest
pins CLOSE_BROWSERS to ()). The end-to-end check runs fake browsers -- copies of cmd.exe under a name of this run's own
(two runs on one PC must not close each other's)."""
from __future__ import annotations

import base64
import os
import secrets
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from app import room_agent
from tests.test_room_agent_own_room import agent, screen  # noqa: F401 -- fixtures, used by name

WIN = sys.platform == "win32"


def test_the_names_are_plain_and_never_the_agent_or_the_shell():
    assert room_agent._browser_names("chrome, msedge ,,firefox") == ("chrome", "msedge", "firefox")
    assert room_agent._browser_names("python,pythonw,explorer,powershell,cmd,svchost,chrome") == ("chrome",)
    assert room_agent._browser_names("chrome'; Stop-Computer; '") == ()
    assert room_agent._browser_names("") == ()
    # OFF unless the machine's .env names them (review 29 Nov: not every room PC with OWN_ROOM; the hall laptop's does)
    src = open(room_agent.__file__, encoding="utf-8").read()
    assert 'CLOSE_BROWSERS = _browser_names(os.getenv("ROOM_AGENT_CLOSE_BROWSERS", ""))' in src


def test_the_script_keeps_her_profile_and_closes_only_what_began_before_the_open(agent):  # noqa: F811
    script = room_agent._close_browsers_script(("chrome", "msedge"), 133_000_000_000_000_000)
    assert "Name='chrome.exe' OR Name='msedge.exe'" in script
    assert "[DateTime]::FromFileTimeUtc(133000000000000000)" in script
    assert str(room_agent.EMMA_SCREEN_PROFILE).replace("'", "''") in script
    assert str(room_agent.GLOBE_PROFILE).replace("'", "''") in script
    # her processes and everything under them are kept; only an older process is stopped
    assert "$_.CreationDate.ToUniversalTime() -lt $since" in script and "-not $keep.Contains" in script
    assert "while ($keep.Count -ne $n)" in script                     # (children of children too)
    assert "-ErrorAction Stop); " in script                           # (a list that cannot be read closes nothing)
    # the pid is read again right before the stop: one freed and given to a new process is not that browser
    assert "if ($cur.StartTime.ToUniversalTime() -lt $since) { $cur | Stop-Process" in script


def test_closed_only_with_the_keeper_on_and_a_name_set(agent, monkeypatch):  # noqa: F811
    ran = []
    monkeypatch.setattr(room_agent, "WINDOWS", True)
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **k: ran.append(cmd) or SimpleNamespace(stdout=b"msedge\r\n", stderr=b""))
    monkeypatch.setattr(room_agent, "CLOSE_BROWSERS", ("chrome", "msedge"))
    monkeypatch.setattr(room_agent, "OWN_ROOM", False)
    assert room_agent._close_browsers(1) == [] and ran == []
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    monkeypatch.setattr(room_agent, "CLOSE_BROWSERS", ())
    assert room_agent._close_browsers(1) == [] and ran == []
    monkeypatch.setattr(room_agent, "CLOSE_BROWSERS", ("chrome", "msedge"))
    assert room_agent._close_browsers(42) == ["msedge"] and room_agent._own["browsers_closed"] == ["msedge"]
    script = base64.b64decode(ran[0][-1]).decode("utf-16-le")
    assert "FromFileTimeUtc(42)" in script


def test_the_thread_starts_only_with_the_keeper_on_and_a_name_set(monkeypatch):
    seen = []
    monkeypatch.setattr(room_agent, "_close_browsers", lambda since: seen.append(since) or [])
    monkeypatch.setattr(room_agent, "WINDOWS", True)
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    monkeypatch.setattr(room_agent, "CLOSE_BROWSERS", ())
    assert room_agent._close_browsers_soon(5) is None
    monkeypatch.setattr(room_agent, "CLOSE_BROWSERS", ("chrome",))
    monkeypatch.setattr(room_agent, "OWN_ROOM", False)
    assert room_agent._close_browsers_soon(5) is None
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    t = room_agent._close_browsers_soon(7)
    t.join(5)
    assert seen == [7]


def test_the_open_closes_them_after_her_window_started_with_the_opens_own_start(screen, monkeypatch):  # noqa: F811
    seen = {}
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    monkeypatch.setattr(room_agent, "_close_browsers_soon",
                        lambda since: seen.update(since=since, at=room_agent._filetime_now(),
                                                  after_popen="popen_at" in seen) or object())
    real_popen = subprocess.Popen

    def popen(cmd, **kw):
        if cmd and str(cmd[0]).endswith("chrome.exe"):
            seen.setdefault("popen_at", room_agent._filetime_now())
        return real_popen(cmd, **kw)

    monkeypatch.setattr(subprocess, "Popen", popen)
    before = room_agent._filetime_now()
    out = room_agent.emma_screen_open(screen.url)
    assert out["ok"] and out["closing_browsers"] is True
    assert seen["after_popen"] is True                                 # (once her window has started)
    assert isinstance(seen["since"], int) and before <= seen["since"] <= seen["popen_at"]


def test_a_failed_open_closes_no_browser(screen, monkeypatch):  # noqa: F811
    called = []
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    monkeypatch.setattr(room_agent, "_close_browsers_soon", lambda since: called.append(since) or object())

    def popen(cmd, **kw):
        raise OSError("no browser")

    monkeypatch.setattr(subprocess, "Popen", popen)
    out = room_agent.emma_screen_open(screen.url)
    assert out["ok"] is False and called == []


def test_health_says_which_browsers_were_closed(agent, monkeypatch):  # noqa: F811
    monkeypatch.setitem(room_agent._own, "browsers_closed", ["msedge"])
    monkeypatch.setattr(room_agent, "CLOSE_BROWSERS", ("chrome", "msedge"))
    own = room_agent.own_room_status()
    assert own["browsers"] == ["chrome", "msedge"] and own["browsers_closed"] == ["msedge"]


@pytest.mark.skipif(not WIN, reason="PowerShell's parser: Windows only -- the browser-closing line is NOT checked here")
def test_powershell_parses_the_browser_closing_line(agent):  # noqa: F811
    path = room_agent.LOG_DIR / "browsers.ps1"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(room_agent._close_browsers_script(("chrome", "msedge"), room_agent._filetime_now()), encoding="utf-8-sig")
    check = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('%s', [ref]$null, [ref]$e); "
             "$e.Count" % str(path).replace("'", "''"))
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", check], capture_output=True,
                         text=True, timeout=60)
    assert out.stdout.strip().splitlines()[-1] == "0", out.stdout + out.stderr


@pytest.mark.skipif(not WIN, reason="a real process list: Windows only -- the closing itself is NOT run here")
def test_on_a_real_process_list_only_an_older_browser_not_hers_is_closed(agent, tmp_path):  # noqa: F811
    """Fake browsers (cmd.exe copied under this run's own name): HERS -- her profile on its command line -- with a child
    of the same name whose command line does NOT carry the profile; THEIRS (another profile) with such a child; both
    older than the open; and LATE, another profile started after the open. Only theirs and its child go."""
    name = "rvbrowserprobe" + secrets.token_hex(3)
    assert not name.startswith(("chrome", "msedge", "firefox"))
    exe = tmp_path / (name + ".exe")
    shutil.copy(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe"), exe)

    def start(profile, child=False):
        # (a command line of our own: list2cmdline's \" quoting is not cmd's -- the inner copy never started)
        inner = ('"%s" /c ping -n 60 127.0.0.1' % exe) if child else "ping -n 60 127.0.0.1"
        line = '"%s" /c "%s >nul & rem --user-data-dir=%s"' % (exe, inner, profile)
        return subprocess.Popen(line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def children(pid):
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              "@(Get-CimInstance Win32_Process -Filter \"Name='%s.exe' AND ParentProcessId=%d\")"
                              " | ForEach-Object { $_.ProcessId }" % (name, pid)],
                             capture_output=True, text=True, timeout=60)
        return [int(x) for x in out.stdout.split() if x.strip().isdigit()]

    def alive(pid):
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              "[bool](Get-Process -Id %d -ErrorAction SilentlyContinue)" % pid],
                             capture_output=True, text=True, timeout=60)
        return out.stdout.strip().endswith("True")

    procs = []
    try:
        hers = start(room_agent.EMMA_SCREEN_PROFILE, child=True)
        theirs = start(tmp_path / "staff-profile", child=True)
        procs += [hers, theirs]
        time.sleep(2.0)
        her_kids, their_kids = children(hers.pid), children(theirs.pid)
        assert len(her_kids) == 1 and len(their_kids) == 1, (her_kids, their_kids)
        since = room_agent._filetime_now()
        time.sleep(1.0)
        late = start(tmp_path / "staff-profile")
        procs.append(late)
        time.sleep(1.0)
        script = room_agent._close_browsers_script((name,), since)
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                              base64.b64encode(script.encode("utf-16-le")).decode("ascii")],
                             capture_output=True, timeout=60)
        said = (out.stdout or b"").decode("utf-8", "replace").split()
        time.sleep(0.5)
        assert theirs.poll() is not None and not alive(their_kids[0]), (said, out.stderr)   # theirs + its child closed
        assert hers.poll() is None and alive(her_kids[0]), said         # hers + its child (no profile on it) kept
        assert late.poll() is None, said                                # started after the open: kept
        assert said == [name]
    finally:
        for p in procs:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
