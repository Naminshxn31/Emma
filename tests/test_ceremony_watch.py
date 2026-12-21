"""scripts/ceremony_watch.py (owner 27 Nov: Claude watches the robot beside the staff on the day -- read-only, one Thai
line per thing worth a look). The rules are pure: the state's changes and the turn log's rows -> lines."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ceremony_watch", ROOT / "scripts" / "ceremony_watch.py")
cw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cw)


def _state(**over):
    s = {"face": {"connected": True}, "mode": {"ceremony_app": True, "warnings": []}, "net": {"level": "ok"},
         "screen_link": {"connected": True, "aloud": 1}, "follow": {}, "order": {"scenes": []}}
    for k, v in over.items():
        s[k] = {**s.get(k, {}), **v} if isinstance(v, dict) else v
    return s


def test_the_first_look_says_only_what_is_wrong_now():
    assert cw.state_alerts(None, _state()) == []
    got = cw.state_alerts(None, _state(screen_link={"connected": False}, net={"level": "offline"}))
    assert any("จอใหญ่ไม่ได้เชื่อม" in x for x in got) and any("เน็ตหลุด" in x for x in got)
    assert all(x.startswith("! ") for x in got)


def test_changes_are_said_once_and_their_recovery_too():
    a, b = _state(), _state(screen_link={"connected": False})
    assert [x for x in cw.state_alerts(a, b) if "จอใหญ่" in x] == ["! จอใหญ่ไม่ได้เชื่อม — กด 'เปิดจอใหญ่' แล้วรอแถวเขียว"]
    assert cw.state_alerts(b, b) == []
    assert cw.state_alerts(b, a) == [". จอใหญ่เชื่อมแล้ว"]
    off = _state(mode={"ceremony_app": False})
    assert cw.state_alerts(a, off) == [". แอป Emma Ceremony ปิดแล้ว"]
    assert cw.state_alerts(_state(net={"level": "offline"}), a) == [". เน็ตกลับแล้ว"]
    silent = _state(screen_link={"connected": True, "aloud": 0})
    assert cw.state_alerts(a, silent) == ["! จอใหญ่เชื่อมแต่ไม่มีเสียง"]


def test_a_failed_order_step_is_said_once():
    step = {"i": 1, "do": "globe", "label_th": "ลูกโลก", "mark": {"state": "failed", "at": 5.0, "error_th": "เครื่องลูกโลกไม่ตอบ"}}
    failed = _state(order={"scenes": [{"n": 10, "steps": [step]}]})
    got = cw.state_alerts(_state(), failed)
    assert got == ["! ขั้น 10.1@5.0 ไม่สำเร็จ: ลูกโลก — เครื่องลูกโลกไม่ตอบ"]
    assert cw.state_alerts(failed, failed) == []


def test_the_log_rows_that_need_a_person():
    rules = cw.LogRules()
    assert rules.row({"event": "event_walk", "phase": "end", "spot": "beside_globe", "state": "arrived"}) == []
    assert rules.row({"event": "event_walk", "phase": "end", "spot": "beside_globe", "state": "blocked"}) == [
        "! เดินไป beside_globe ไม่ถึง: blocked"]
    assert rules.row({"event": "upstream_closed", "code": 1008, "stage": "receive"}) == []     # the idle close: normal
    assert rules.row({"event": "upstream_closed", "code": 1011, "stage": "receive"})[0].startswith("! สาย Gemini หลุด")
    assert rules.row({"event": "globe_clip", "op": "play", "ok": True, "sound": False}) == [
        "! ลูกโลกเล่นแล้วแต่ไม่มีเพลง — จอใหญ่ไม่ได้เชื่อม"]
    assert rules.row({"event": "event_cue", "id": "s07_l02", "ok": True, "clip": "tech_presentation",
                      "clip_ok": False, "clip_error": "no_hall_page"}) == ["! วิดีโอหลังบท s07_l02 ไม่ขึ้น: no_hall_page"]
    assert rules.row({"event": "event_order", "n": 8, "i": 0, "do": "cue", "ok": False, "error": "not_ready"}) == []
    assert rules.row({"event": "session_end", "reason": "idle_timeout"}) == []
    assert rules.row({"event": "event_order", "do": "lights_confirm", "ok": False, "error": "taken",
                      "cue": "s08_l08"})[0].startswith(". Emma ไม่ได้พูดยืนยัน (s08_l08)")


def test_a_mic_of_pure_zeros_is_said_after_a_streak_and_once():
    rules = cw.LogRules()
    zero = {"event": "mic_report", "verdict": "DIGITAL SILENCE"}
    said = [line for _ in range(cw.SILENT_REPORTS + 3) for line in rules.row(zero)]
    assert len(said) == 1 and "ความเงียบ" in said[0]
    assert rules.row({"event": "mic_report", "verdict": "speech"}) == [". ไมค์มีเสียงแล้ว"]


def test_it_never_reads_anybodys_words_out():
    src = (ROOT / "scripts" / "ceremony_watch.py").read_text(encoding="utf-8")
    assert 'r.get("heard")' not in src and 'r.get("said")' not in src and 'r.get("text")' not in src


def test_a_failed_read_on_a_slow_wifi_keeps_its_place(monkeypatch):
    """Rehearsal 27 Nov 10:16: adb timed out, the size read as 0, the place went to 0 -- and the whole morning's log was
    said again as news ("walk to guest_1 not reached" x5, the lights, the big screen)."""
    said, answers = [], iter([None, b"oops", b"120\n"])
    monkeypatch.setattr(cw, "_say", said.append)
    monkeypatch.setattr(cw, "_adb", lambda serial, cmd: next(answers) if cmd.startswith("wc") else b"")
    rules = cw.LogRules()
    assert cw._read_log("s", "p", 100, rules) == 100          # (timeout)
    assert cw._read_log("s", "p", 100, rules) == 100          # (not a number)
    assert cw._read_log("s", "p", 130, rules) == 120          # (a new, shorter file: the day turned over)
    assert said == []
    assert cw._log_size(b"0\n") == 0 and cw._log_size(None) is None
