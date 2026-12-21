"""scripts/analyze_no_reply.py: every moment somebody spoke and Emma did not answer, with its reason -- and never
the words anybody said. Synthetic rows only, shaped like the robot's turn log (app/turnlog.py)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("analyze_no_reply", ROOT / "scripts" / "analyze_no_reply.py")
anr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(anr)

SID = "a" * 32
SECRET = "โทร 0812345678 ชื่อสมชายใจดี"          # a guest's words: must never reach the output


def _rows(spec: list[tuple]) -> list[dict]:
    """[(t, event, {fields}), ...] -> rows as read_rows gives them."""
    out = []
    for n, (t, event, fields) in enumerate(spec):
        row = {"t": t, "event": event, **fields}
        row.setdefault("session_id", SID)
        if row["session_id"] is None:
            del row["session_id"]
        row["_s"], row["_n"] = anr._sec(t), n
        out.append(row)
    return out


def _write(tmp_path: Path, name: str, spec: list[tuple], junk: bool = False) -> Path:
    path = tmp_path / name
    lines = []
    for t, event, fields in spec:
        row = {"t": t, "event": event, **fields}
        row.setdefault("session_id", SID)
        if row["session_id"] is None:
            del row["session_id"]
        lines.append(json.dumps(row, ensure_ascii=False))
    if junk:
        lines += ["{not json", "[1, 2, 3]", json.dumps({"event": "heard"}), json.dumps({"t": "xx", "event": "said"}),
                  json.dumps({"t": "10:00:59", "noevent": 1}), ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _start(t="10:00:00"):
    return [(t, "session_start", {"provider": "gemini"}), (t, "metric_usage", {})]


def _one(rows, **kw):
    res = anr.analyze(rows, **kw)
    assert len(res["utts"]) == 1, res["utts"]
    return res, res["utts"][0]


def test_an_answered_question_is_not_a_moment():
    res, u = _one(_rows(_start() + [
        ("10:00:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("10:00:07", "heard", {"text": SECRET}),
        ("10:00:08", "metric_first_audio", {}),
        ("10:00:08", "said", {"text": "ค่ะ ยินดีค่ะ"}),
    ]))
    assert u["verdict"] == "answered"
    assert u["letters"] == anr._letters(SECRET) > 0


def test_walk_quiet_drop_is_named_and_says_whether_a_walk_was_on():
    spec = _start() + [
        ("10:00:05", "focus_open", {"reason": "near voice", "rms": 0.07}),
        ("10:00:06", "heard", {"text": SECRET}),
        ("10:00:08", "noise_reply_dropped", {"rms": 0.07, "letters": 20, "why": "walking"}),
    ]
    _, u = _one(_rows(spec))
    assert u["verdict"] == "unanswered" and u["reason"] == "drop_walking"
    assert anr.REASONS["drop_walking"][1] == anr.SUSPECT
    assert any("ไม่มีการเดินของงาน" in e for e in u["evidence"])
    walking = _start() + [("10:00:01", "event_walk", {"phase": "start", "session_id": None})] + spec[2:]
    _, u = _one(_rows(walking))
    assert any("มีการเดินของงานอยู่" in e for e in u["evidence"])
    # the staff phone's hand drive (event_drive) ended a moment ago: WALK_QUIET still holds ~15 s after the wheels
    driven = _start() + [("09:59:50", "event_drive", {"phase": "start", "session_id": None}),
                         ("10:00:00", "event_drive", {"phase": "end", "session_id": None})] + spec[2:]
    _, u = _one(_rows(driven))
    assert any("event_drive" in e for e in u["evidence"])


def test_reasons_in_the_ceremony():
    base = _start() + [("10:00:00", "ceremony_app", {"action": "on", "replies": "cues"}),
                       ("10:00:01", "event_live", {"action": "open", "cue": "adhoc", "session_id": None})]
    res, u = _one(_rows(base + [
        ("10:00:05", "focus_open", {"reason": "ceremony live window", "rms": 0.03}),
        ("10:00:06", "heard", {"text": SECRET}),
        ("10:00:08", "noise_reply_dropped", {"letters": 20, "why": "not_named"}),
    ]))
    assert u["mode"] == "ceremony" and u["reason"] == "drop_not_named"
    assert anr.REASONS["drop_not_named"][1] == anr.DESIGN
    # nothing at all from the model in the ceremony: its own rule (answer when named), not a fault
    _, u = _one(_rows(base + [
        ("10:00:05", "focus_open", {"reason": "ceremony live window", "rms": 0.03}),
        ("10:00:06", "heard", {"text": SECRET}),
    ]))
    assert u["reason"] == "cer_model_quiet"
    # the same silence outside the ceremony is suspect
    _, u = _one(_rows(_start() + [
        ("10:00:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("10:00:06", "heard", {"text": SECRET}),
    ]))
    assert u["reason"] == "model_no_turn" and anr.REASONS["model_no_turn"][1] == anr.SUSPECT


def test_a_recorded_line_answers_and_a_late_reply_is_late():
    _, u = _one(_rows(_start() + [
        ("10:00:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("10:00:06", "heard", {"text": SECRET}),
        ("10:00:09", "event_cue", {"id": "s02_l03", "ok": True, "session_id": None}),
    ]))
    assert u["verdict"] == "answered"
    _, u = _one(_rows(_start() + [
        ("10:00:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("10:00:06", "heard", {"text": SECRET}),
        ("10:00:21", "metric_first_audio", {}),
    ]), within=10, late=30)
    assert u["verdict"] == "late" and u["delay"] == 15


def test_heard_only_call_with_the_reply_row_first_is_answered():
    """Focus off: no focus_open; the reply row may land in the same second as (before) the transcript."""
    _, u = _one(_rows(_start() + [
        ("10:00:06", "metric_first_audio", {}),
        ("10:00:07", "heard", {"text": SECRET}),
    ]))
    assert u["verdict"] == "answered" and not u["opened"]


def test_door_moments_and_the_sentence_that_got_in():
    res = anr.analyze(_rows(_start() + [
        ("10:00:05", "focus_deny", {"reason": "no face in front", "rms": 0.05}),
        ("10:00:06", "focus_deny", {"reason": "no face in front", "rms": 0.06}),      # same burst
        ("10:00:20", "focus_deny", {"reason": "no face in front", "rms": 0.05}),
        ("10:00:21", "focus_open", {"reason": "near voice", "rms": 0.07}),            # ...got in after all
        ("10:00:22", "metric_first_audio", {}),
        ("10:00:40", "vad_floor", {"rms": 0.015, "floor": 0.02}),
        ("10:00:50", "vad_floor", {"rms": 0.0001, "floor": 0.02, "why": "silence"}),    # a dead mic, no voice
        ("10:00:55", "vad_floor", {"rms": 0.0001, "floor": 0.0005}),                   # ...as an older row says it
    ]))
    kinds = [(anr._hms(d["s"]), d["kind"]) for d in res["doors"]]
    assert kinds == [("10:00:05", "no face in front"), ("10:00:40", "vad_floor")]
    assert res["doors"][0]["rms"] == 0.06


def test_digital_silence_stretch_and_calls():
    spec = _start()
    for i in range(8):
        spec.append(("10:01:%02d" % (i * 5), "mic_report", {"verdict": "DIGITAL SILENCE", "peak": 0.0}))
    spec.append(("10:02:00", "mic_report", {"verdict": "too quiet to be speech"}))
    spec.append(("10:03:00", "session_end", {"reason": "idle_timeout"}))
    other = "b" * 32
    spec.append(("10:04:00", "session_start", {"session_id": other}))
    spec.append(("10:04:07", "voice_ready", {"session_id": other, "connect_ms": 6900}))
    spec.append(("10:04:10", "mic_report", {"verdict": "speech level reached but no segment opened",
                                             "session_id": other}))
    res = anr.analyze(_rows(spec))
    assert [(x["n"], anr._hms(x["from"]), anr._hms(x["to"])) for x in res["ds"]] == [(8, "10:00:55", "10:01:35")]
    # deaf from the hang-up to the next line being able to hear (voice_ready), not to its start
    assert res["gaps"] == [{"from": anr._sec("10:03:00"), "to": anr._sec("10:04:07"), "after": "idle_timeout"}]
    assert res["sessions"][other]["loud_no_seg"] == [anr._sec("10:04:10")]


def test_modes_ceremony_event_and_unknown():
    cer, ev, other = "c" * 32, "e" * 32, "o" * 32
    res = anr.analyze(_rows([
        ("09:00:00", "session_start", {"session_id": other}),
        ("09:10:00", "session_end", {"session_id": other, "reason": "idle_timeout"}),
        ("10:00:00", "session_start", {"session_id": cer}),
        ("10:00:00", "ceremony_app", {"session_id": cer, "action": "on", "replies": "cues"}),
        ("10:05:00", "ceremony_handoff", {"session_id": None, "app": "event", "ok": True}),
        ("10:05:00", "ceremony_app", {"session_id": cer, "action": "off", "why": "browser_closed"}),
        ("10:05:00", "session_end", {"session_id": cer, "reason": "browser_closed"}),
        ("10:05:08", "session_start", {"session_id": ev}),
    ]))
    modes = {sid: s["mode"] for sid, s in res["sessions"].items()}
    assert modes == {other: "other", cer: "ceremony", ev: "event"}


def test_cli_never_prints_a_guests_words(tmp_path, capsys):
    spec = _start() + [
        ("10:00:02", "face_seen", {"kind": "known", "name": "สมชายใจดี", "score": 0.6}),
        ("10:00:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("10:00:06", "heard", {"text": SECRET}),
        ("10:00:07", "lookup", {"query": SECRET, "best_title": SECRET}),
        ("10:00:08", "noise_reply_dropped", {"letters": 20, "why": "walking"}),
        ("10:00:09", "tool_error", {"name": "move_body", "error": SECRET}),
        ("10:00:30", "focus_deny", {"reason": "no face in front", "rms": 0.09}),
        # (later than --late: the question above stays unanswered; `said` is written after the reply gates, so a
        # dropped reply never has one)
        ("10:00:40", "said", {"text": "คุณสมชายใจดี " + SECRET}),
    ]
    path = _write(tmp_path, "robot-20261127.jsonl", spec, junk=True)
    assert anr.main([str(path), "--all"]) == 0
    out = capsys.readouterr().out
    assert "0812345678" not in out and "สมชาย" not in out
    assert "2026-11-27" in out and "WALK_QUIET" in out and "กล้องไม่เห็นหน้า" in out


def test_cli_time_window_and_missing_files(tmp_path, capsys):
    spec = _start("09:00:00") + [
        ("09:00:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("09:00:06", "heard", {"text": SECRET}),
        ("09:00:08", "bare_ack_dropped", {}),
        ("18:30:05", "focus_open", {"reason": "ok", "rms": 0.08}),
        ("18:30:06", "heard", {"text": SECRET}),
        ("18:30:08", "reply_stall", {"stage": "nudge", "wait_s": 8.0}),
    ]
    path = _write(tmp_path, "2026-11-26.jsonl", spec)
    assert anr.main([str(path), "--from", "18:00", "--to", "23:30"]) == 0
    out = capsys.readouterr().out
    assert "18:30:05" in out and "REPLY_STALL" in out
    assert "09:00:05" not in out and "SILENCE_BARE_ACK" not in out
    assert anr.main([str(tmp_path / "nope.jsonl")]) == 2


def test_every_reason_has_a_label_and_a_tag():
    for code, (label, tag) in {**anr.REASONS, **anr.DOORS}.items():
        assert label and tag in (anr.DESIGN, anr.SUSPECT, anr.UNKNOWN), code
