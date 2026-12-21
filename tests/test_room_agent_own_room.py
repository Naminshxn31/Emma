"""While Emma is on the room's screen, the screen and the sound are hers (owner 28 Nov 2026, the hall laptop .250: "เวลาที่
เปิดวิดีโอ หรือเปิดเพลง เราสามารถปิดหรือหยุดทุกอย่างแล้วเราใช้ทั้งจอและเสียงเลยได้ไหม" -> "ทำเลย"; app/room_agent.py `_own_room_*`).

The keeper itself (PowerShell + C# Core Audio / user32) was run end to end on the dev PC 28 Nov, scoped to a child process
it started (a silent sound + one window): its session muted and its window minimized while up, both back after the stop
file, the notifications setting as it was, the state file gone -- not here: a crash mid-test would leave a developer's
PC muted. Here: the script it is given, the wiring into open/close, and (Windows only) PowerShell's own parser on the
script and the read-only check."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import room_agent

WIN = sys.platform == "win32"


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setattr(room_agent, "LOG_DIR", tmp_path / "room-agent")
    monkeypatch.setattr(room_agent, "EMMA_SCREEN_PROFILE", tmp_path / "room-agent" / "emma-screen")
    monkeypatch.setattr(room_agent, "GLOBE_PROFILE", tmp_path / "room-agent" / "globe-screen")
    monkeypatch.setitem(room_agent._own, "proc", None)
    monkeypatch.setitem(room_agent._own, "token", "")
    return tmp_path


def test_the_script_has_every_value_filled_in(agent, monkeypatch):
    s = room_agent._own_script(4242, 70)
    assert "__" not in s.replace("__init__", "")                     # (no placeholder left)
    assert "$volume = 70" in s and "$agentPid = 4242" in s and "$mode = 'hold'" in s and "$only = $null" in s
    assert str(room_agent.EMMA_SCREEN_PROFILE) in s and str(room_agent.GLOBE_PROFILE) in s
    assert "namespace EmmaRoom" in s
    d = room_agent._own_script(1, -1, mode="check", only=(7, 8))
    assert "$mode = 'check'" in d and "foreach ($x in @(7, 8))" in d and "$volume = -1" in d
    assert "foreach ($x in @(5))" in room_agent._own_script(1, -1, only=(5,))       # (one pid: review 28 Nov, a cast threw)


def test_a_quote_in_a_path_cannot_end_the_string(agent, monkeypatch):
    monkeypatch.setattr(room_agent, "EMMA_SCREEN_PROFILE", Path("C:/x/O'Neil/emma-screen"))
    s = room_agent._own_script(1, -1)
    assert "O''Neil" in s and "O'Neil" not in s.replace("O''Neil", "")


@pytest.mark.parametrize("raw,want", [("", -1), ("70", 70), ("150", 100), ("-3", 0), ("loud", -1), ("55.6", 55)])
def test_the_volume_setting(monkeypatch, raw, want):
    monkeypatch.setenv("ROOM_AGENT_SCREEN_VOLUME", raw)
    assert room_agent._own_volume() == want


def test_the_command_is_a_short_loader_of_the_script_file(agent):
    cmd = room_agent._own_command("Write-Output 1", "t.ps1")
    assert cmd[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert len(" ".join(cmd)) < 2000                                  # (the script itself is past 32,767 encoded)
    assert (room_agent.LOG_DIR / "t.ps1").read_text(encoding="utf-8-sig") == "Write-Output 1"


# ---- wired into open / close -----------------------------------------------------------------------------------

class _Proc:
    def __init__(self, alive=True):
        self.alive, self.waited, self.pid = alive, None, 4321

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        self.waited = timeout
        self.alive = False
        return 0


@pytest.fixture
def screen(agent, monkeypatch):
    started = []
    monkeypatch.setattr(room_agent, "WINDOWS", True)
    monkeypatch.setattr(room_agent, "_emma_browser", lambda: "C:/chrome.exe")
    monkeypatch.setattr(room_agent, "_pick_display", lambda which: {"x": 0, "y": 0, "width": 1920, "height": 1080,
                                                                     "device": "DISPLAY1"})
    monkeypatch.setattr(room_agent, "_emma_windows", lambda close, profile=None: 0)
    monkeypatch.setattr(room_agent, "_bring_to_front", lambda *a, **k: True)
    monkeypatch.setattr(room_agent, "monitor", lambda state: {"ok": True})
    monkeypatch.setattr(room_agent, "_keep_display_on", lambda on: None)
    monkeypatch.setattr(room_agent, "_close_players", lambda: [])   # (its own test below)
    monkeypatch.setattr(room_agent, "_close_browsers", lambda since: [])   # (never this PC's own browser: below)

    def popen(cmd, **kw):
        started.append(cmd)
        return _Proc()

    monkeypatch.setattr(subprocess, "Popen", popen)
    return SimpleNamespace(started=started, url="http://192.168.79.4:8002/mirror?show=1")


def _keepers(started):
    return [c for c in started if c and c[0] == "powershell"]


def test_opening_her_screen_takes_the_room(screen, monkeypatch):
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    out = room_agent.emma_screen_open(screen.url)
    assert out["ok"] is True and out["room"] is True
    assert len(_keepers(screen.started)) == 1 and screen.started[0][0] == "C:/chrome.exe"   # (the window first)


def test_off_the_screen_opens_as_before(screen, monkeypatch):
    monkeypatch.setattr(room_agent, "OWN_ROOM", False)
    out = room_agent.emma_screen_open(screen.url)
    assert out["ok"] is True and out["room"] is False and _keepers(screen.started) == []


def test_a_reopen_keeps_the_one_keeper(screen, monkeypatch):
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    room_agent.emma_screen_open(screen.url)
    room_agent.emma_screen_open(screen.url)
    assert len(_keepers(screen.started)) == 1


def test_closing_asks_its_own_keeper_and_does_not_wait(screen, monkeypatch):
    # (the robot gives a close 4-10 s: review 28 Nov -- the keeper puts the room back within ~1.5 s on its own)
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    room_agent.emma_screen_open(screen.url)
    proc, token = room_agent._own["proc"], room_agent._own["token"]
    assert room_agent.emma_screen_close()["ok"] is True
    assert room_agent._own_paths(token)[0].is_file() and proc.waited is None


def test_an_open_right_after_a_close_starts_a_new_keeper_and_leaves_the_old_ones_stop(screen, monkeypatch):
    # review 28 Nov: the next open deleted the stop file the old keeper had not seen yet -- two keepers held the room
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    room_agent.emma_screen_open(screen.url)
    old = room_agent._own["token"]
    room_agent.emma_screen_close()
    room_agent.emma_screen_open(screen.url)
    assert len(_keepers(screen.started)) == 2 and room_agent._own["token"] != old
    assert room_agent._own_paths(old)[0].is_file()


def test_a_reopen_while_the_old_keeper_lingers_takes_the_room_again(screen, monkeypatch):
    # review round 2: after a close the keeper deletes its stop file and lingers (still running) -- the open read
    # "alive, no stop file" as still holding and started nothing: the show ran with nothing muted
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    room_agent.emma_screen_open(screen.url)
    old = room_agent._own["token"]
    room_agent.emma_screen_close()
    room_agent._own_paths(old)[0].unlink()             # (the keeper put back, deleted its stop file, lingers)
    assert room_agent._own["proc"].poll() is None
    room_agent.emma_screen_open(screen.url)
    assert len(_keepers(screen.started)) == 2 and room_agent._own["token"] != old


def test_a_close_with_no_keeper_of_this_agent_is_still_a_close(screen):
    # (a keeper of an agent before this one ends on its own when that agent's process is gone)
    assert room_agent._own["proc"] is None
    assert room_agent.emma_screen_close()["ok"] is True
    assert not list(room_agent.LOG_DIR.glob("*.stop")) if room_agent.LOG_DIR.exists() else True


def test_a_keeper_that_cannot_start_does_not_stop_the_screen(screen, monkeypatch):
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    monkeypatch.setattr(room_agent, "_own_script", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    out = room_agent.emma_screen_open(screen.url)
    assert out["ok"] is True and out["room"] is False


def test_not_windows_changes_nothing(agent, monkeypatch):
    monkeypatch.setattr(room_agent, "WINDOWS", False)
    assert room_agent._own_room_start() is False and room_agent._own_room_stop() is False
    assert room_agent._own_room_putback_left() is False
    assert not room_agent.LOG_DIR.exists() or not list(room_agent.LOG_DIR.iterdir())


def test_at_boot_a_state_left_behind_is_put_back(agent, monkeypatch):
    # review 28 Nov: a reboot mid-show left notifications off until the next show
    started = []
    monkeypatch.setattr(room_agent, "WINDOWS", True)
    monkeypatch.setattr(room_agent, "_own_spawn", lambda script, name: started.append(script) or _Proc())
    assert room_agent._own_room_putback_left() is False and started == []          # (nothing left: nothing run)
    state = room_agent._own_paths()[1]
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("{}", encoding="utf-8")
    assert room_agent._own_room_putback_left() is True and "$mode = 'putback'" in started[0]


# ---- on Windows: PowerShell's own reading of it ---------------------------------------------------------------

@pytest.mark.skipif(not WIN, reason="PowerShell's parser / Core Audio: Windows only -- the keeper script is NOT checked here")
def test_powershell_parses_the_keeper(agent):
    for script in (room_agent._own_script(1, 70), room_agent._own_script(1, -1, mode="check", only=(5,)),
                   room_agent._own_script(1, -1, mode="putback")):
        path = room_agent.LOG_DIR / "parse.ps1"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(script, encoding="utf-8-sig")
        check = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('%s', [ref]$null, [ref]$e); "
                 "$e.Count" % str(path).replace("'", "''"))
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", check], capture_output=True,
                             text=True, timeout=60)
        assert out.stdout.strip().splitlines()[-1] == "0", out.stdout + out.stderr


@pytest.mark.skipif(not WIN, reason="Core Audio / user32: Windows only -- the read-only check is NOT run here")
def test_the_read_only_check_reads_the_pc(agent):
    out = room_agent.own_room_check()
    if not out.get("ok") and "audio" in str(out).lower():
        pytest.skip("no audio endpoint on this machine -- the check is NOT run: %s" % out)
    assert out["ok"] is True and isinstance(out["sessions"], list) and 0.0 <= out["master_volume"] <= 1.0


# ---- the hall's clip player is closed (owner 28 Nov ~18:30: "ปิดโปรแกรมคลิปทิ้งเลย") ------------------------------

def test_the_players_are_closed_by_name_and_only_with_the_keeper_on(agent, monkeypatch):
    ran = []
    monkeypatch.setattr(room_agent, "WINDOWS", True)
    monkeypatch.setattr(room_agent, "CLOSE_PLAYERS", ("Microsoft.Media.Player", "vlc"))
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or SimpleNamespace(stdout=b"vlc\r\n", stderr=b""))
    monkeypatch.setattr(room_agent, "OWN_ROOM", False)
    assert room_agent._close_players() == [] and ran == []
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    assert room_agent._close_players() == ["vlc"]
    import base64
    script = base64.b64decode(ran[0][-1]).decode("utf-16-le")
    assert "'Microsoft.Media.Player', 'vlc'" in script and "Stop-Process -Id $x.Id -Force -ErrorAction Stop" in script
    assert "Microsoft.ZuneMusic_" in script and "ZuneVideo" not in script        # (Video.UI is not in this list)


def test_a_player_name_that_is_not_a_plain_name_is_dropped():
    assert room_agent._player_names("vlc, x'; Remove-Item C:\\ ,Video.UI,,") == ("vlc", "Video.UI")
    # (review 28 Nov: never the everyday browser, this agent or the Windows shell, whatever the setting says)
    assert room_agent._player_names("chrome,msedge,python,pythonw,explorer,powershell,vlc") == ("vlc",)
    assert "ZuneMusic" not in room_agent._close_players_script(("vlc",))
    assert "ZuneVideo_" in room_agent._close_players_script(("Video.UI",))
    assert room_agent._player_names("") == ()
    assert room_agent.CLOSE_PLAYERS == room_agent._player_names("Microsoft.Media.Player,Video.UI,wmplayer,vlc")


def test_opening_her_screen_closes_the_players_before_her_window(screen, monkeypatch):
    order = []
    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    monkeypatch.setattr(room_agent, "_close_players_soon", lambda: order.append("players") or object())
    real_popen = subprocess.Popen

    def popen(cmd, **kw):
        order.append("popen:" + str(cmd[0]))
        return real_popen(cmd, **kw)

    monkeypatch.setattr(subprocess, "Popen", popen)
    out = room_agent.emma_screen_open(screen.url)
    assert out["closing_players"] is True
    assert order[0] == "players" and order[1] == "popen:C:/chrome.exe"


def test_health_says_whether_the_room_is_held(agent, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(room_agent, "OWN_ROOM", True)
    log = room_agent._own_paths()[2]
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(chr(10).join(["line %d" % i for i in range(8)]
                                + ["2026-11-28 10:00:00 state not saved: C:\\Users\\someone\\x.json"]), encoding="utf-8")
    monkeypatch.setitem(room_agent._own, "proc", _Proc())
    monkeypatch.setitem(room_agent._own, "token", "t1")
    monkeypatch.setitem(room_agent._own, "stopped", False)
    monkeypatch.setattr(room_agent, "WINDOWS", True)
    own = TestClient(room_agent.create_app()).get("/health").json()["own_room"]
    # (no login on /health: an error line keeps its time and what happened, never its text -- review 28 Nov)
    assert own["on"] is True and own["holding"] is True
    assert own["log"] == ["line %d" % i for i in range(3, 8)] + ["2026-11-28 10:00:00 state not saved"]
    room_agent._own_room_stop()
    assert TestClient(room_agent.create_app()).get("/health").json()["own_room"]["holding"] is False


@pytest.mark.skipif(not WIN, reason="PowerShell's parser: Windows only -- the player-closing line is NOT checked here")
def test_powershell_parses_the_player_closing_line(agent):
    for names in (("vlc",), room_agent._player_names("Microsoft.Media.Player,Video.UI,wmplayer,vlc")):
        path = room_agent.LOG_DIR / "players.ps1"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(room_agent._close_players_script(names), encoding="utf-8-sig")
        check = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('%s', [ref]$null, [ref]$e); "
                 "$e.Count" % str(path).replace("'", "''"))
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", check], capture_output=True,
                             text=True, timeout=60)
        assert out.stdout.strip().splitlines()[-1] == "0", out.stdout + out.stderr


def test_the_keeper_never_mutes_a_browser_of_her_kind(agent):
    # (28 Nov 19:14: a sound began the second her page dropped and was muted -- her kind of browser is never muted now;
    # a guest's YouTube plays on under her window)
    script = room_agent._own_script(1, -1)
    assert "$browsers = @('chrome', 'msedge')" in script
    loop = script[script.index("foreach ($s in $sessions) {"):]
    assert loop.index("if ($browsers -contains $leaf) { continue }") < loop.index("SetSessionMute($s.Id, $true)")
