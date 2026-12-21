#!/usr/bin/env python3
"""Why did Emma not answer? Every moment somebody spoke and no reply audio followed, with the row that explains it.

Owner 27 Nov 2026, after a day at the floor-1 venue with the Emma Event / Emma Ceremony apps: "มีจังหวะที่หุ่นไม่ตอบ
... เช็คเรื่องเสียง บทพูดด้วย". Read-only: it reads turn logs (data/logs/*.jsonl, or the robot's copy) and prints.

    python scripts/analyze_no_reply.py data/logs/robot-20261126.jsonl data/logs/robot-20261127.jsonl
    python scripts/analyze_no_reply.py LOG [LOG ...] [--from 18:00] [--to 23:30] [--within 10] [--all]

**Never prints what anybody said.** `heard` / `said` text is reduced to a letter count, and the fields that carry a
guest's words or name (`text`, `query`, `name`, `best_title`, `error`) are never read out -- only event names,
reasons, codes and numbers from a whitelist (`_SAFE_KEYS`).

What counts as "somebody spoke" (only what the log really has):
  * a segment that OPENED and went to Gemini: a `focus_open` row (FOCUS_ENABLED) -- its words, if any, are the
    `heard` rows after it; with focus off a `heard` row starts the utterance itself;
  * speech that never reached Gemini, a door said no: `focus_deny` (the camera rule) and `vad_floor` (too quiet;
    why="silence" is a dead/muted mic, not a voice, and is not counted as speech);
  * `mic_report` windows of 5 s: DIGITAL SILENCE = the mic delivered exact zeros (nobody can be heard at all), and
    "speech level reached but no segment ..." = loud audio no door let in.
What counts as her reply: `metric_first_audio` or a non-empty `said` in the same call (both written after the reply
gates -- a dropped reply writes neither), a recorded line (`event_cue` ok, `ceremony_follow` fire ok).

Each unanswered utterance gets ONE reason (the first that fits, in the order of `_explain`) with a Thai label and a
tag: [ตั้งใจ] = a rule doing what it was written for (staff should know it, or the owner decides), [น่าสงสัย] = looks
like a bug or a fault, [ไม่ทราบ] = nothing in the log explains it. Rows are named exactly as app/ writes them:
noise_reply_dropped/bare_ack_dropped/event_cue_model_held/reply_stall/model_fallback/session_fresh/upstream_closed/
reconnect/transcript_overrun (app/providers/gemini.py), focus_open/focus_deny (app/focus.py), vad_floor (app/vad_gate.py),
silent_turn/idle_timeout/session_end/mic_report/mic_state (app/session.py), mic_hold (app/wake.py), ceremony_app/
event_live (app/ceremony.py), tool_refused (app/tools/registry.py). A reply the gate drops and the guest then talks
over leaves no row (the gate logs only at turn_complete): such a line shows the next drop as a hint.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# ---- labels ---------------------------------------------------------------------------------------------------

DESIGN, SUSPECT, UNKNOWN = "ตั้งใจ", "น่าสงสัย", "ไม่ทราบ"

#: reason code -> (Thai label, tag). One place, so the totals and the moment lines say the same thing.
REASONS: dict[str, tuple[str, str]] = {
    # NoiseReplyGate (app/providers/transcript_filter.py) -> `noise_reply_dropped` why
    "drop_walking": ("WALK_QUIET ทิ้งคำตอบ: ระบบเห็นว่าฐานล้อขยับ (ไม่ใช่การเดินของงาน)", SUSPECT),
    "drop_clip": ("กำลังเล่นคลิปบนจอใหญ่ ทิ้งคำตอบ", DESIGN),
    "drop_not_named": ("พิธี: ไม่ได้เรียกชื่อ Emma ทิ้งคำตอบ", DESIGN),
    "drop_cue_only": ("พิธีตามบท: หน้าต่างตอบสดปิด ทิ้งคำตอบ", DESIGN),
    "drop_cue_matched": ("พิธี: คำพูดตรงบท เล่นบทแทนคำตอบสด", DESIGN),
    "drop_thai_ignored": ("พิธีอังกฤษล้วน: ไม่ตอบคำไทย", DESIGN),
    "drop_thai_reply": ("พิธีอังกฤษล้วน: คำตอบออกมาเป็นไทย ถูกทิ้ง", DESIGN),
    "drop_recited_line": ("พิธี: โมเดลท่องบทเองเป็นคำตอบสด ถูกทิ้ง", DESIGN),
    "drop_noise": ("เสียงเบาและสั้น ฟังไม่ออก ทิ้งคำตอบ (NOISE_REPLY_NEAR_RMS)", DESIGN),
    "drop_other": ("คำตอบถูกทิ้งที่ประตูคำตอบ (เหตุอื่น)", SUSPECT),
    "drop_bare_ack": ("โมเดลตอบแค่ \"ค่ะ\" ถูกทิ้ง (SILENCE_BARE_ACK) = โมเดลเห็นว่าไม่ได้พูดกับเธอ", DESIGN),
    "cue_held": ("บทที่อัดไว้กำลังเล่น คำตอบของโมเดลถูกกักไว้", DESIGN),
    "line_closed": ("สายจบระหว่างรอคำตอบ", SUSPECT),
    "reconnect": ("Gemini ปิดสาย ต่อใหม่ระหว่างคำถาม", SUSPECT),
    "stall": ("Gemini ไม่ตอบ ตัวเฝ้าไล่ถามซ้ำ (REPLY_STALL)", SUSPECT),
    "fallback": ("ย้ายสายไปโมเดลสำรอง/เปิด session ใหม่", SUSPECT),
    "silent_turn": ("โมเดลส่งคำแต่ไม่มีเสียงตามมา", SUSPECT),
    "tool_refused": ("เครื่องมือถูกปฏิเสธ (พิธีตามบท) เลยไม่มีคำตอบ", DESIGN),
    "follow_hold": ("พิธี follow: คำตอบถูกพักรอตัดสินว่าตรงบท", DESIGN),
    "cer_follow": ("พิธี follow ตัดสินว่าไม่ใช่คำของเธอ", DESIGN),
    "cer_deaf": ("พิธีตามบท นอกหน้าต่างตอบสด: ไมค์ถูกส่งเป็นความเงียบ", DESIGN),
    "offline": ("เน็ตหลุด", SUSPECT),
    "no_words": ("เปิดช่วงเสียงแต่ถอดเป็นคำไม่ได้ (เสียงห้อง/ปรบมือ) โมเดลไม่ตอบ", DESIGN),
    "tool_no_reply": ("โมเดลเรียกเครื่องมือแล้วไม่พูดต่อ", SUSPECT),
    "cut_by_speech": ("เขาพูดต่อก่อนเสียงเธอออก เทิร์นถูกตัด (ดูบรรทัดถัดไป)", UNKNOWN),
    "model_silent": ("Gemini เริ่มเทิร์นแต่จบเงียบ ไม่มีเสียง", SUSPECT),
    "model_no_turn": ("Gemini ไม่เริ่มคำตอบเลย (ไม่มี metric_turn_start)", SUSPECT),
    "cer_model_quiet": ("พิธี: โมเดลเงียบเอง (กฎพิธี: ตอบเมื่อถูกเรียกชื่อ/ตรงบท)", DESIGN),
    "unknown": ("ไม่พบเหตุใน log", UNKNOWN),
}

#: Doors before Gemini: `focus_deny` reason / `vad_floor` -> (label, tag).
DOORS: dict[str, tuple[str, str]] = {
    "no face in front": ("กล้องไม่เห็นหน้า (FOCUS_REQUIRE_FACE) เสียงไม่ถึงโมเดล", DESIGN),
    "no camera": ("กล้องไม่มีภาพ เสียงไม่ถึงโมเดล", SUSPECT),
    "faces in front are silent": ("หน้าที่เห็นไม่ขยับปาก เสียงไม่ถึงโมเดล", DESIGN),
    "voice from elsewhere": ("เสียงมาจากทิศอื่น เสียงไม่ถึงโมเดล", DESIGN),
    "another voice": ("เสียงคนอื่นแทรก เสียงไม่ถึงโมเดล", DESIGN),
    "not the main speaker": ("ไม่ใช่คนหลักที่คุยอยู่ เสียงไม่ถึงโมเดล", DESIGN),
    "nobody near": ("ไลดาร์ไม่เห็นใครใกล้ เสียงไม่ถึงโมเดล", DESIGN),
    "vad_floor": ("เสียงเบากว่าพื้น VAD_MIN_RMS เสียงไม่ถึงโมเดล", DESIGN),
}

MODE_TH = {"ceremony": "พิธี", "event": "Event", "other": "Event/ขาย?", "none": "ไม่มีสาย"}

#: Keys printed from an evidence row. Never `text`, `query`, `name`, `best_title`, `error`, `heard` (a string there
#: would be words): see the module docstring.
_SAFE_KEYS = ("why", "reason", "stage", "code", "outcome", "road", "verdict", "action", "phase", "state", "cue",
              "letters", "chars", "audio_ms", "rms", "wait_s", "quiet_s", "after_tool", "still", "waited_s")

_SEGMENT_KEEP_S = 20.0       # a `heard` this long after its utterance's last row starts a new one
_BURST_S = 3.0               # door rows of one sentence
_GOT_IN_S = 3.0              # a door's "no" followed by an open this soon: the sentence got in after all
RECENT_WHEELS_S = 20.0       # a walk or hand drive that ended this recently still holds WALK_QUIET (15 s + polls)
DEAF_GAP_S = 10.0            # no call that can hear for this long is listed (a re-dial takes 1-20 s: voice_ready)
_DAY = re.compile(r"(\d{4})-?(\d{2})-?(\d{2})")


def _sec(t) -> int | None:
    if not isinstance(t, str):
        return None
    parts = t.split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        nums = [int(p) for p in parts] + ([0] if len(parts) == 2 else [])
    except ValueError:
        return None
    h, m, s = nums
    if not (0 <= h < 48 and 0 <= m < 60 and 0 <= s < 61):
        return None
    return h * 3600 + m * 60 + s


def _hms(s: float | int | None) -> str:
    if s is None:
        return "--:--:--"
    s = int(s)
    return "%02d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _letters(text) -> int:
    """Letters of a transcript, never the text: spaces and punctuation do not count."""
    if not isinstance(text, str):
        return 0
    return sum(1 for ch in text if ch.isalnum() or "฀" <= ch <= "๿")


def _evidence(row: dict) -> str:
    out = []
    for k in _SAFE_KEYS:
        v = row.get(k)
        if v is None or isinstance(v, (dict, list)):
            continue
        if isinstance(v, float):
            v = round(v, 3)
        if isinstance(v, str):
            v = v[:28]
        out.append("%s=%s" % (k, v))
    return row.get("event", "?") + ("(" + " ".join(out) + ")" if out else "")


def read_rows(path: Path) -> list[dict]:
    """One dict per readable line; broken lines and rows without a usable time are skipped."""
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for n, line in enumerate(f):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or not isinstance(row.get("event"), str):
                continue
            s = _sec(row.get("t"))
            if s is None:
                continue
            row["_s"], row["_n"] = s, n
            rows.append(row)
    return rows


def day_of(path: Path) -> str:
    m = _DAY.search(path.name)
    return "%s-%s-%s" % m.groups() if m else path.stem


# ---- the analysis (pure: rows in, a dict out) ----------------------------------------------------------------

def _new_session(sid: str, s: int) -> dict:
    return {"sid": sid, "start": s, "ready": None, "end": None, "end_reason": None, "ceremony": False, "event": False,
            "ds": 0, "mic": 0, "loud_no_seg": [], "muted_from": None, "muted": []}


def analyze(rows: list[dict], *, within: float = 10.0, late: float = 30.0) -> dict:
    """Rows of ONE day, in file order. Returns sessions, utterances (with verdicts), door moments, DS stretches."""
    sessions: dict[str, dict] = {}
    by_sid: dict[str | None, list[dict]] = defaultdict(list)
    utts: list[dict] = []
    pending: dict[str, list[dict]] = defaultdict(list)
    replies: dict[str, list[tuple[int, str]]] = defaultdict(list)
    doors: list[dict] = []
    opens: dict[str, list[int]] = defaultdict(list)
    ds_windows: list[tuple[int, str | None]] = []
    state = {"ceremony_sid": None, "replies": None, "live": False, "walk": False, "drive": False, "clip": False,
             "offline": False, "hold": False, "current": None}
    spans: dict[str, list] = defaultdict(list)       # state name -> [(from, to)]
    span_open: dict[str, int] = {}
    last_s = 0

    def flip(name: str, on: bool, s: int) -> None:
        if on and name not in span_open:
            span_open[name] = s
        elif not on and name in span_open:
            spans[name].append((span_open.pop(name), s))

    def session(sid, s):
        if sid not in sessions:
            sessions[sid] = _new_session(sid, s)
        return sessions[sid]

    for row in rows:
        e, s, sid = row["event"], row["_s"], row.get("session_id")
        sid = sid if isinstance(sid, str) and sid else None
        last_s = max(last_s, s)
        row["_state"] = dict(state)
        by_sid[sid].append(row)
        if sid is not None:
            sess = session(sid, s)
        if e == "session_start" and sid:
            state["current"] = sid
            sessions[sid]["start"] = s
        elif e == "voice_ready" and sid and sessions[sid]["ready"] is None:
            sessions[sid]["ready"] = s                    # the line is up: from here she can hear
        elif e == "session_end" and sid:
            sessions[sid]["end"], sessions[sid]["end_reason"] = s, row.get("reason")
            for u in pending.pop(sid, []):
                u["closed_at"] = s
            if sessions[sid]["muted_from"] is not None:
                sessions[sid]["muted"].append((sessions[sid]["muted_from"], s))
                sessions[sid]["muted_from"] = None
        elif e == "ceremony_app":
            if row.get("action") == "on":
                state["ceremony_sid"], state["replies"] = sid, row.get("replies")
                if sid:
                    sessions[sid]["ceremony"] = True
                flip("ceremony", True, s)
            elif row.get("action") == "off":
                state["ceremony_sid"], state["replies"], state["live"] = None, None, False
                flip("ceremony", False, s)
                flip("live", False, s)
        elif e == "event_live" and row.get("action") in ("open", "close"):
            state["live"] = row.get("action") == "open"
            flip("live", state["live"], s)
        elif e in ("event_walk", "event_drive") and row.get("phase") in ("start", "end"):
            key = "walk" if e == "event_walk" else "drive"
            state[key] = row.get("phase") == "start"
            if not state[key]:
                state[key + "_ended"] = s         # walk_frames' motion check says "moving" ~15 s past the wheels
            flip(key, state[key], s)
        elif e == "event_clip" and row.get("phase"):
            state["clip"] = row.get("phase") == "playing"
            flip("clip", state["clip"], s)
        elif e == "net_state":
            state["offline"] = row.get("state") == "offline"
            flip("offline", state["offline"], s)
        elif e == "mic_hold" and isinstance(row.get("on"), bool):
            state["hold"] = row["on"]
            flip("hold", row["on"], s)
        elif e == "mic_state" and sid and isinstance(row.get("muted"), bool):
            if row["muted"] and sess["muted_from"] is None:
                sess["muted_from"] = s
            elif not row["muted"] and sess["muted_from"] is not None:
                sess["muted"].append((sess["muted_from"], s))
                sess["muted_from"] = None
        elif e == "ceremony_handoff" and row.get("app") == "event" and row.get("ok"):
            state["handoff_at"] = s

        if sid and (e.startswith("event_") or e in ("debut_start", "debut_down")) and not sessions[sid]["ceremony"]:
            sessions[sid]["event"] = True
        if e == "session_start" and sid and s - state.get("handoff_at", -10**9) <= 60:
            sessions[sid]["event"] = True

        # -- the guest's side --
        if e == "focus_open" and sid:
            u = {"sid": sid, "start": s, "last": s, "opened": True, "letters": 0, "heard": 0,
                 "rms": _num(row.get("rms")), "door": row.get("reason"), "answered": None, "closed_at": None}
            utts.append(u)
            pending[sid].append(u)
            opens[sid].append(s)
        elif e == "heard" and sid:
            letters = _letters(row.get("text"))
            target = pending[sid][-1] if pending[sid] else None
            if target is None or s - target["last"] > _SEGMENT_KEEP_S:
                target = {"sid": sid, "start": s, "last": s, "opened": False, "letters": 0, "heard": 0,
                          "rms": None, "door": None, "answered": None, "closed_at": None}
                utts.append(target)
                pending[sid].append(target)
            target["letters"] += letters
            target["heard"] += 1
            target["last"] = s
        elif e in ("focus_deny", "vad_floor"):
            if e == "vad_floor" and (row.get("why") == "silence" or (_num(row.get("floor")) or 0) < 0.001):
                continue                                  # a muted/dead mic's dither, not a voice
            kind = row.get("reason") if e == "focus_deny" else "vad_floor"
            doors.append({"sid": sid, "s": s, "kind": kind or "?", "rms": _num(row.get("rms")),
                          "floor": _num(row.get("floor"))})
        elif e == "mic_report" and sid:
            sess["mic"] += 1
            verdict = str(row.get("verdict") or "")
            if verdict.startswith("DIGITAL SILENCE"):
                sess["ds"] += 1
                ds_windows.append((s, sid))
            elif verdict.startswith("speech level reached but"):
                sess["loud_no_seg"].append(s)

        # -- her side --
        reply = None
        if e == "metric_first_audio":
            reply = "audio"
        elif e == "said" and ((isinstance(row.get("text"), str) and row["text"].strip()) or row.get("withheld")):
            reply = "said"
        elif e == "event_cue" and row.get("ok") is True:
            reply = "line"
        elif e == "ceremony_follow" and row.get("action") == "fire" and row.get("ok") is True:
            reply = "line"
        if reply is not None:
            target_sid = sid or state["current"]
            if target_sid:
                replies[target_sid].append((s, reply))
                # her voice closes what came before it: a later `heard` is a new utterance
                pending[target_sid] = [u for u in pending.get(target_sid, []) if u["start"] > s]

    for name, began in list(span_open.items()):
        spans[name].append((began, last_s))
    newest = max(sessions.values(), key=lambda x: x["start"], default=None)
    for sid, sess in sessions.items():
        if sess["end"] is None:
            sess["end"] = max((r["_s"] for r in by_sid.get(sid, [])), default=sess["start"])
            # The last call of the file may just go on past the copy; an earlier one with no session_end row ended
            # with the server (a reboot, the robot switched off, a crash).
            sess["end_reason"] = sess["end_reason"] or ("log_ends" if sess is newest else "no_end_row")
        if sess["muted_from"] is not None:
            sess["muted"].append((sess["muted_from"], sess["end"]))
        sess["mode"] = "ceremony" if sess["ceremony"] else "event" if sess["event"] else "other"
    previous = None
    for sess in sorted(sessions.values(), key=lambda x: x["start"]):
        # The app does not change between two calls a minute apart unless the ceremony app took the robot (its own
        # row) -- a call after an Event call's idle hang-up is the Event app's next call.
        if (sess["mode"] == "other" and previous is not None and previous["mode"] == "event"
                and sess["start"] - previous["end"] <= 60):
            sess["mode"] = "event"
        previous = sess
    for sid, sess in sessions.items():
        # An Event face with no session-tagged event row: an event-control row inside its span is the Event app.
        if sess["mode"] == "other" and any(
                r["event"].startswith(("event_walk", "event_tour", "event_box", "event_scene", "event_manual"))
                and sess["start"] <= r["_s"] <= sess["end"] for r in by_sid.get(None, [])):
            sess["mode"] = "event"

    # -- verdicts --
    for u in utts:
        u["mode"] = sessions.get(u["sid"], {}).get("mode", "other")
        u["end"] = max(u["start"], u["last"])
        lead = 0 if u["opened"] else 2           # a heard-only utterance: its reply may sit in the same second
        after = [t for t, _ in replies.get(u["sid"], []) if t >= u["start"] - lead]
        first = min(after) if after else None
        u["reply_at"] = first
        if first is not None and first - u["end"] <= within:
            u["verdict"] = "answered"
        elif first is not None and first - u["end"] <= late:
            u["verdict"] = "late"
            u["delay"] = first - u["end"]
        else:
            u["verdict"] = "unanswered"
        if u["verdict"] != "answered":
            u["reason"], u["evidence"] = _explain(u, by_sid, within)

    # -- doors: one moment per burst, and only when the sentence did not get in a moment later --
    door_moments: list[dict] = []
    for d in doors:
        prev = door_moments[-1] if door_moments else None
        if (prev is not None and prev["sid"] == d["sid"] and prev["kind"] == d["kind"]
                and d["s"] - prev["last"] <= _BURST_S):
            prev["last"] = d["s"]
            prev["rms"] = max(x for x in (prev["rms"], d["rms"], 0.0) if x is not None)
            continue
        door_moments.append({**d, "last": d["s"]})
    kept = []
    for d in door_moments:
        got_in = any(d["s"] <= t <= d["last"] + _GOT_IN_S for t in opens.get(d["sid"], []))
        if got_in:
            continue
        d["mode"] = sessions.get(d["sid"], {}).get("mode", "none") if d["sid"] else "none"
        kept.append(d)

    # -- mic delivering exact zeros: stretches of consecutive DS windows (5 s each) --
    ds_stretches = []
    for s, sid in ds_windows:
        last = ds_stretches[-1] if ds_stretches else None
        if last is not None and last["sid"] == sid and s - last["to"] <= 12:
            last["to"], last["n"] = s, last["n"] + 1
        else:
            ds_stretches.append({"sid": sid, "from": max(0, s - 5), "to": s, "n": 1,
                                 "mode": sessions.get(sid, {}).get("mode", "other")})

    # -- calls: from one call's end to the next call being able to hear (its voice_ready, else its start) --
    ordered = sorted(sessions.values(), key=lambda x: x["start"])
    gaps = []
    for a, b in zip(ordered, ordered[1:]):
        hears = b["ready"] if b["ready"] is not None else b["start"]
        if hears - a["end"] >= DEAF_GAP_S:
            gaps.append({"from": a["end"], "to": hears, "after": a["end_reason"]})

    return {"sessions": sessions, "utts": utts, "doors": kept, "ds": ds_stretches, "spans": dict(spans),
            "gaps": gaps, "rows": len(rows), "within": within, "late": late}


def _explain(u: dict, by_sid: dict, within: float) -> tuple[str, list[str]]:
    """The first reason that fits, in this order, from the rows around the utterance (same call, or no call)."""
    lo, hi = u["start"] - 1, u["end"] + within + 3
    near = [r for r in by_sid.get(u["sid"], []) + by_sid.get(None, []) if lo <= r["_s"] <= hi]
    near.sort(key=lambda r: (r["_s"], r["_n"]))
    ev = lambda r: [_evidence(r)]                      # noqa: E731
    named = {}
    for r in near:
        named.setdefault(r["event"], r)
    st = (by_sid.get(u["sid"]) or [{}])
    state = next((r.get("_state") for r in reversed(st) if r.get("_s", 10**9) <= u["start"]), None) or {}

    r = named.get("noise_reply_dropped")
    if r is not None:
        why = str(r.get("why") or "noise")
        code = "drop_" + why if "drop_" + why in REASONS else (
            "drop_walking" if why.startswith("quiet_") else "drop_other")
        extra = []
        if code == "drop_walking":
            recent = [k for k in ("walk", "drive") if state.get(k)
                      or u["start"] - state.get(k + "_ended", -10 ** 9) <= RECENT_WHEELS_S]
            extra = (["(ขับมือจากมือถืออยู่/เพิ่งจบ — event_drive)"] if "drive" in recent
                     else ["(มีการเดินของงานอยู่/เพิ่งจบ)"] if recent
                     else ["(ไม่มีการเดินของงาน/ขับมือ ในช่วงนี้)"])
        return code, ev(r) + extra
    for event, code in (("bare_ack_dropped", "drop_bare_ack"), ("event_cue_model_held", "cue_held")):
        if event in named:
            return code, ev(named[event])
    if (u.get("closed_at") is not None and u["closed_at"] <= hi) or "session_end" in named:
        r = named.get("idle_timeout") or named.get("session_end")
        return "line_closed", ev(r) if r else ["session_end"]
    if "upstream_closed" in named:
        return "reconnect", ev(named["upstream_closed"]) + ev(named["reconnect"]) if "reconnect" in named \
            else ev(named["upstream_closed"])
    if "reply_stall" in named:
        stages = sorted({str(r.get("stage")) for r in near if r["event"] == "reply_stall"})
        return "stall", ["reply_stall(stage=%s)" % ",".join(stages)]
    for event in ("model_fallback", "session_fresh"):
        if event in named:
            return "fallback", ev(named[event])
    if "silent_turn" in named:
        return "silent_turn", ev(named["silent_turn"])
    for event in ("tool_refused", "quick_ask_ignored"):
        if event in named:
            return "tool_refused", ev(named[event])
    r = named.get("follow_reply_hold")
    if r is not None and r.get("still"):
        return "follow_hold", ev(r)
    verdicts = [r for r in near if r["event"] == "ceremony_follow" and r.get("action") in ("eval", "off_script")
                and r.get("verdict") in ("not_called", "closed", "blocked", "too_early", None)]
    if verdicts and u["mode"] == "ceremony":
        return "cer_follow", ev(verdicts[-1])
    if state.get("offline"):
        return "offline", ["net_state(state=offline)"]
    if state.get("clip"):
        return "drop_clip", ["event_clip(playing)"]
    if state.get("ceremony_sid") and state.get("replies") == "cues" and not state.get("live"):
        return "cer_deaf", ["ceremony_app(replies=cues) event_live=closed"]
    if u["opened"] and u["letters"] == 0:
        return "no_words", []
    tools = [r for r in near if r["event"] == "tool"]
    # A reply the gate drops and the guest then cuts leaves no row of its own (NoiseReplyGate logs only at
    # turn_complete): the next drop in this call, if one follows soon, is the likely story.
    later = next((r for r in by_sid.get(u["sid"], []) if hi < r["_s"] <= u["end"] + 30
                  and r["event"] == "noise_reply_dropped"), None)
    hint = ["(ใน 30 วิถัดไป " + _evidence(later) + ")"] if later is not None else []
    cut = [r for r in near if r["event"] == "metric_turn_end" and r.get("reason") in ("new_speech", "interrupted")]
    if cut:
        return "cut_by_speech", ev(cut[0]) + (["tool x%d" % len(tools)] if tools else []) + hint
    if tools:
        return "tool_no_reply", ["tool x%d" % len(tools)] + hint
    turn = [r for r in near if r["event"] == "metric_turn_end"]
    if turn:
        return "model_silent", ev(turn[-1]) + hint
    if "metric_turn_start" in named:
        return "model_silent", ["metric_turn_start"] + hint
    if any(r["event"].startswith("metric_") for r in by_sid.get(u["sid"], [])):
        # In the ceremony app the prompt itself tells her to stay quiet unless called by name or on the script
        # (CEREMONY_NAME_FIRST / CEREMONY_ANSWER_NAMED): no output at all is that rule, not a fault.
        return ("cer_model_quiet" if u["mode"] == "ceremony" else "model_no_turn"), hint
    return "unknown", hint


# ---- printing ---------------------------------------------------------------------------------------------------

def _in_range(s: int, lo: int | None, hi: int | None) -> bool:
    return (lo is None or s >= lo) and (hi is None or s <= hi)


def _mins(seconds: float) -> str:
    return "%.1f นาที" % (seconds / 60.0)


def report(name: str, res: dict, *, lo=None, hi=None, show_all=False, loud=0.04, mode=None, out=print) -> dict:
    """Print one day; return its counters for the grand total."""
    within = res["within"]
    out("")
    out("=" * 100)
    out("%s   แถว %d   (ไม่ได้คำตอบ = ไม่มีเสียงตอบภายใน %g วิ หลังเขาพูดจบ)" % (name, res["rows"], within))
    out("=" * 100)

    sessions = sorted(res["sessions"].values(), key=lambda x: x["start"])
    out("\n[ช่วงเวลาของแต่ละสาย / แอป]")
    for sess in sessions:
        if not _in_range(sess["end"], lo, None) or not _in_range(sess["start"], None, hi):
            continue
        ds = sess["ds"] * 5
        muted = sum(b - a for a, b in sess["muted"])
        out("  %s–%s  %-11s %6s  จบ:%-15s%s%s" % (
            _hms(sess["start"]), _hms(sess["end"]), MODE_TH[sess["mode"]], _mins(sess["end"] - sess["start"]),
            str(sess["end_reason"])[:15],
            ("  ไมค์ศูนย์ล้วน %s" % _mins(ds)) if ds else "",
            ("  ปิดไมค์ %s" % _mins(muted)) if muted else ""))
    for label, key in (("หน้าต่างตอบสดของพิธีเปิด", "live"), ("การเดินของงาน (event_walk)", "walk"),
                       ("ขับมือ (event_drive)", "drive"), ("คลิปบนจอใหญ่", "clip"), ("เน็ตหลุด", "offline"),
                       ("ปิดไมค์ค้าง (mic_hold)", "hold")):
        spans = [(a, b) for a, b in res["spans"].get(key, []) if _in_range(b, lo, None) and _in_range(a, None, hi)]
        if spans:
            total = sum(b - a for a, b in spans)
            out("  %s: %d ครั้ง รวม %s" % (label, len(spans), _mins(total)))
    for g in res["gaps"]:
        if _in_range(g["from"], lo, hi):
            out("  ไม่มีสายที่ฟังได้ %s–%s (%d วิ) หลังสายก่อนจบเพราะ %s — ช่วงนี้หุ่นไม่ได้ฟังใครเลย"
                % (_hms(g["from"]), _hms(g["to"]), g["to"] - g["from"], g["after"]))

    utts = [u for u in res["utts"] if _in_range(u["start"], lo, hi)]
    shown = [u for u in utts if u["verdict"] != "answered" and (mode is None or u["mode"] == mode)
             and (show_all or u["letters"] > 0 or u["reason"] != "no_words")]
    out("\n[คำพูดที่ไปถึงโมเดลแต่ไม่ได้คำตอบ]  (ตัวอักษร = ความยาวคำที่ถอดได้ ไม่แสดงคำ)")
    if not shown:
        out("  — ไม่มี —")
    for u in shown:
        label, tag = REASONS[u["reason"]]
        delay = ("ตอบช้า %d วิ: " % u["delay"]) if u["verdict"] == "late" else ""
        opened = ("เปิด:%s rms=%.3f" % (u["door"], u["rms"])) if u["opened"] and u["rms"] is not None else (
            "เปิด:%s" % u["door"] if u["opened"] else "ได้ยิน(ไม่มีแถวเปิด)")
        out("  %s %-10s %-34s %3d ตัวอักษร → %s%s [%s]  %s" % (
            _hms(u["start"]), MODE_TH[u["mode"]], opened[:34], u["letters"], delay, label, tag,
            " ".join(u["evidence"])[:160]))

    doors = [d for d in res["doors"] if _in_range(d["s"], lo, hi)]
    listed = [d for d in doors if (show_all or (d["rms"] or 0) >= loud) and (mode is None or d["mode"] == mode)]
    out("\n[เสียงที่ถูกกันก่อนถึงโมเดล]  %d ช่วง (แสดง %d ช่วงที่ดัง ≥ %.2f; --all แสดงทั้งหมด)"
        % (len(doors), len(listed), loud))
    for d in listed:
        label, tag = DOORS.get(d["kind"], ("ประตู %s" % d["kind"], UNKNOWN))
        out("  %s %-10s rms=%s → %s [%s]" % (_hms(d["s"]), MODE_TH[d["mode"]],
                                             "?" if d["rms"] is None else "%.3f" % d["rms"], label, tag))

    ds = [x for x in res["ds"] if _in_range(x["to"], lo, None) and _in_range(x["from"], None, hi)]
    long_ds = [x for x in ds if x["n"] >= 6 or show_all]
    out("\n[ไมค์ส่งศูนย์ล้วน (DIGITAL SILENCE) = ไม่มีใครถูกได้ยินเลย]  %d ช่วง รวม %s"
        % (len(ds), _mins(sum(x["n"] * 5 for x in ds))))
    for x in long_ds:
        out("  %s–%s  %-10s %s" % (_hms(x["from"]), _hms(x["to"]), MODE_TH[x["mode"]], _mins(x["n"] * 5)))

    loud_ns = Counter()
    for sess in sessions:
        for s in sess["loud_no_seg"]:
            if _in_range(s, lo, hi):
                loud_ns[sess["mode"]] += 1
    if loud_ns:
        out("\n[เสียงดังถึงระดับพูดที่ไมค์ แต่ไม่มีช่วงพูดเปิด]  (หน้าต่าง 5 วิ ต่อแอป — ประตู/พิธีตามบท/เดิน กันไว้)")
        for mode, n in loud_ns.most_common():
            out("  %-10s %d หน้าต่าง" % (MODE_TH[mode], n))

    # -- totals --
    counts = {"reasons": Counter(), "doors": Counter(), "modes": defaultdict(Counter)}
    for u in utts:
        m = counts["modes"][u["mode"]]
        m["utterances"] += 1
        m[u["verdict"]] += 1
        if u["verdict"] != "answered":
            counts["reasons"][u["reason"]] += 1
    for d in doors:
        counts["doors"][d["kind"]] += 1
        counts["modes"][d["mode"]]["blocked"] += 1
    for x in ds:
        counts["modes"][x["mode"]]["ds_s"] += x["n"] * 5
    for sess in sessions:
        if _in_range(sess["end"], lo, None) and _in_range(sess["start"], None, hi):
            counts["modes"][sess["mode"]]["call_s"] += sess["end"] - sess["start"]
            counts["modes"][sess["mode"]]["calls"] += 1
    _totals(counts, out)
    return counts


def _totals(counts: dict, out=print, title="[รวมตามเหตุผล]") -> None:
    out("\n" + title)
    if not counts["reasons"] and not counts["doors"]:
        out("  — ไม่มี —")
    for code, n in counts["reasons"].most_common():
        label, tag = REASONS[code]
        out("  %4d  %s [%s]" % (n, label, tag))
    for kind, n in counts["doors"].most_common():
        label, tag = DOORS.get(kind, ("ประตู %s" % kind, UNKNOWN))
        out("  %4d  %s [%s]" % (n, label, tag))
    out("\n[รวมตามแอป]")
    for mode in ("ceremony", "event", "other", "none"):
        m = counts["modes"].get(mode)
        if not m:
            continue
        out("  %-10s สาย %d รวม %s | คำพูดถึงโมเดล %d: ตอบ %d, ตอบช้า %d, ไม่ตอบ %d | ถูกกันก่อนถึงโมเดล %d | ไมค์ศูนย์ล้วน %s"
            % (MODE_TH[mode], m["calls"], _mins(m["call_s"]), m["utterances"], m["answered"], m["late"],
               m["unanswered"], m["blocked"], _mins(m["ds_s"])))


def _merge(total: dict, part: dict) -> None:
    total["reasons"].update(part["reasons"])
    total["doors"].update(part["doors"])
    for mode, c in part["modes"].items():
        total["modes"][mode].update(c)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                                   # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Every moment somebody spoke to Emma and no reply audio followed.")
    ap.add_argument("logs", nargs="+", type=Path, help="turn log(s), one JSON object per line")
    ap.add_argument("--from", dest="lo", help="HH:MM (each file's own day)")
    ap.add_argument("--to", dest="hi", help="HH:MM")
    ap.add_argument("--within", type=float, default=10.0, help="seconds after the end of speech (default 10)")
    ap.add_argument("--late", type=float, default=30.0, help="a reply after --within but before this = 'late'")
    ap.add_argument("--loud", type=float, default=0.04, help="door moments listed from this rms (default 0.04)")
    ap.add_argument("--mode", choices=("ceremony", "event", "other"),
                    help="list only this app's moments (the totals stay whole)")
    ap.add_argument("--all", action="store_true", help="also list segments with no words, quiet door moments, "
                                                         "short DIGITAL SILENCE stretches")
    args = ap.parse_args(argv)
    lo = _sec(args.lo) if args.lo else None
    hi = _sec(args.hi) if args.hi else None
    if (args.lo and lo is None) or (args.hi and hi is None):
        ap.error("--from/--to take HH:MM or HH:MM:SS")
    if hi is not None and args.hi and args.hi.count(":") == 1:
        hi += 59
    total = {"reasons": Counter(), "doors": Counter(), "modes": defaultdict(Counter)}
    done = 0
    for path in sorted(args.logs, key=lambda p: (day_of(p), p.name)):
        if not path.is_file():
            print("ไม่พบไฟล์: %s" % path, file=sys.stderr)
            continue
        res = analyze(read_rows(path), within=args.within, late=args.late)
        part = report("%s (%s)" % (path.name, day_of(path)), res, lo=lo, hi=hi, show_all=args.all, loud=args.loud,
                      mode=args.mode)
        _merge(total, part)
        done += 1
    if done > 1:
        print("\n" + "#" * 100)
        _totals(total, title="[รวมทุกไฟล์ ตามเหตุผล]")
    return 0 if done else 2


if __name__ == "__main__":
    raise SystemExit(main())
