"""Card 2's prompter: the MC's own screen, and the "ตามบท" (script-only) mode (owner 27 Nov 2026, after the rehearsal).

"ส่วนของการการ์ด 2 ลองทำแบบที่เป็นคอนเสิร์จเขาทำ ที่จะมีอีกจอให้ดูว่าต่อต้องพูดอะไรหลังจากที่ emma พูดบทก่อนหน้าไป เราอาจจะให้มัน
ตามสคริปเลย จะปิดด้นสด แต่ก็ต้องฟังคำถาม ... อาจจะให้มันขึ้นจออีกอันน่าจะเป็นไอแพด ให้รู้ว่าต้องถามเกี่ยวกับเรื่องนี้หุ่นก็จะตอบ หรือคนกด
บทเล่น ... ของเดิมก็เก็บไว้ ของใหม่ก็จะเอามาลองดูว่าอันไหนจะดีกว่า"

Two things, both beside card 2's follow mode (app/ceremony_follow.py), neither replacing it:

* **The prompter page** (/ceremony-prompter on the staff listener, app/event_control_server.py): a concert's confidence
  monitor for Khun Miki. NEXT = the question he asks next (its topic, its words with the ones to say highlighted, a
  Thai hint for staff), NOW = what Emma is doing, THEN = the question after it, and how far the card has got. The words
  on it come from data/ceremony/floor1_ceremony.prompter.json (the shared 17-question page's own wording) and the
  running order's marks -- **never a word anybody said** (CLAUDE.md "ห้ามคำลูกค้าออกจอ"; and a misheard caption on the
  MC's screen looks like a failure): only cue ids, kinds of verdict, and an "I heard you" tick. Its poll is not the
  walk's heartbeat -- the iPad cannot stop anything.
* **The "ตามบท" mode** (`on()`: CEREMONY_PROMPTER_MODE, switched at runtime by staff on that page, no deploy). Card 2
  still listens and decides exactly as before; then a FILTER: only the question the prompter shows as NEXT, or the one
  after it (a question he skipped), may be played by his words (`holds`). An earlier one asked again, one further on,
  a line of the extra file (app/ceremony_extra.py) -- nothing plays and she stays silent; staff can press any line on
  the cards page. And no live answer at all (`ceremony_follow.may_answer` is False, `_off_script` is silent). What
  stays: her own question's reply windows (s05_l06, s05_l11 -- those are the next question by construction), the
  `after` rule of the lights, the name rule, the gates, the continuations, the chained jokes, every press of the cards
  page. Off (the default) = not one decision changes: every hook here answers "as before" first.

What counts as "the next question": the order's host cues (host.json kind "host") minus the ones this file marks
`skip` (s07_l07, the dashboard: not on the MC's list since 26 Nov), those not taken yet (done / skipped / running) and
not behind the order's last step, in order -- the first is NEXT, the second THEN. A host cue the file does not know is
shown with its English host line (never silently dropped).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.ceremony_prompter")

FORMAT = "emma-ceremony-prompter-v1"
#: The staff's switch: None = CEREMONY_PROMPTER_MODE (the .env start value); True / False = staff set it on the page.
#: `mono` = when it was last set or last used by card 2 (the age rule, `_aged`); `restored` = the kept file was read;
#: `kept` = when the kept file was last written (monotonic).
MODE: dict = {"on": None, "at": None, "by": None, "mono": None, "restored": False, "kept": None}
#: The switch is kept on disk next to the order's own kept state (review 27 Nov: a server that died mid-ceremony came
#: back OFF -- her live answers back, the badge "NORMAL", nobody told). It follows the order's age rule
#: (EVENT_CEREMONY_MAX_S, app/event_order.py `_restore_once` / `_expire_old`): untouched that long = yesterday's, back to
#: the .env start value -- on restart and in memory alike -- so a rehearsal's "on" does not carry into another day. Card 2
#: running with it counts as touching it (a ceremony set up in the morning is not "old" in the afternoon); written again
#: at most every KEEP_TOUCH_S while in use.
KEEP_TOUCH_S = 300.0
#: How long the NOW line keeps "not the next question" / "off the script" after his words, and the "heard" tick.
NOT_NEXT_SHOW_S = 10.0
HEARD_SHOW_S = 90.0
#: "Emma goes on by herself" is shown this long after her last line went quiet (ceremony_follow plays a continuation
#: CONTINUE_DELAY_S after it, once the host is quiet too -- a little more for that).
CONTINUES_SHOW_S = 5.0
#: How many questions may play by his words in the mode: the next, and the one after it (a question he skipped).
ALLOWED = 2
_STOCK: dict = {}

NOT_NEXT_TH = "โหมดตามบท: ไม่ใช่คำถามถัดไป — Emma เงียบ (ทีมงานกดบทเองได้)"
SILENT_TH = "โหมดตามบท: คำถามนอกบท — Emma ไม่ตอบสด"
MODE_ON = {"en": "Script only", "th": "ตามบท — เล่นเฉพาะคำถามถัดไป ไม่ตอบสด"}
MODE_OFF = {"en": "Normal", "th": "ปกติ — ถามข้ามได้ ตอบสดเมื่อเรียกชื่อ"}


def reset() -> None:
    """Memory only (a restart): the kept file is read again at the next look."""
    MODE.update(on=None, at=None, by=None, mono=None, restored=False, kept=None)
    _STOCK.clear()


# ---- the mode -----------------------------------------------------------------------------

def state_path() -> Path | None:
    """Next to the order's kept state and the walk's run file (data/events/.run/, gitignored; tests: their own tmp)."""
    from app import event_walk

    return event_walk.RUN_DIR / "prompter.json"


def _keep() -> None:
    """Write the switch (atomically: tmp then replace). None = no staff choice: the file goes."""
    target = state_path()
    if target is None:
        return
    try:
        if MODE["on"] is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(json.dumps({"about": "card 2's prompter mode as staff set it (app/ceremony_prompter.py)",
                                       "on": bool(MODE["on"]), "by": MODE["by"], "set_at": MODE["at"],
                                       "saved_at": time.time()}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(target)
        MODE["kept"] = time.monotonic()
    except OSError:
        logger.exception("ceremony prompter: could not keep the mode")


def _restore_once() -> None:
    """The first look after a start: staff's switch as kept, if it is from this ceremony (the order's age rule)."""
    if MODE["restored"]:
        return
    MODE["restored"] = True
    target = state_path()
    if target is None:
        return
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        logger.exception("ceremony prompter: the kept mode could not be read")
        return
    saved, now = raw.get("saved_at") if isinstance(raw, dict) else None, time.time()
    if not isinstance(raw.get("on") if isinstance(raw, dict) else None, bool) or not isinstance(saved, (int, float)) \
            or isinstance(saved, bool) or saved > now + 60:
        # (a clock nobody trusts -- dated ahead of this one: event_order's rule, review 7 Nov A7)
        logger.info("ceremony prompter: the kept mode is unreadable or dated ahead -- the .env start value")
        return
    age = now - float(saved)
    if age > settings.event_ceremony_max_s:
        turnlog.record("ceremony_prompter", action="restore", kept=False, age_s=round(age))
        return                                           # yesterday's: the .env start value
    MODE.update(on=raw["on"], at=raw.get("set_at") if isinstance(raw.get("set_at"), (int, float)) else saved,
                by=str(raw.get("by") or "kept")[:16], mono=time.monotonic() - age, kept=time.monotonic())
    turnlog.record("ceremony_prompter", action="restore", kept=True, on=raw["on"], age_s=round(age))


def _in_use() -> bool:
    try:
        from app import ceremony_follow

        return bool(ceremony_follow.STATE.get("on"))
    except Exception:                                    # noqa: BLE001
        return False


def _aged() -> None:
    """The age rule in memory (event_order `_expire_old`'s): staff's switch untouched -- not set, card 2 not run with it
    -- for EVENT_CEREMONY_MAX_S goes back to the .env start value, and its file with it. In use = touched (the file
    rewritten at most every KEEP_TOUCH_S, so a restart mid-ceremony finds it fresh)."""
    if MODE["on"] is None or MODE["mono"] is None:
        return
    now = time.monotonic()
    if _in_use():
        MODE["mono"] = now
        if MODE["kept"] is None or now - MODE["kept"] >= KEEP_TOUCH_S:
            _keep()
        return
    if now - MODE["mono"] > settings.event_ceremony_max_s:
        turnlog.record("ceremony_prompter", action="expired", on=bool(MODE["on"]), age_s=round(now - MODE["mono"]))
        MODE.update(on=None, at=None, by=None, mono=None)
        _keep()


def on() -> bool:
    """The "ตามบท" mode is on: staff's switch (kept across a restart), else CEREMONY_PROMPTER_MODE. Never raises
    (unknown = off, as before)."""
    try:
        _restore_once()
        _aged()
        value = MODE["on"]
        return bool(settings.ceremony_prompter_mode if value is None else value)
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony prompter: the mode")
        return False


def set_mode(want: bool, by: str = "page") -> dict:
    """Staff's two taps on the prompter page. The action the button showed, never a toggle. Kept on disk."""
    was = on()
    MODE.update(on=bool(want), at=time.time(), by=str(by)[:16], mono=time.monotonic())
    _keep()
    turnlog.record("ceremony_prompter", action="mode", on=bool(want), was=was, by=MODE["by"])
    return {"ok": True, "on": on(), "changed": was != on()}


def mode_view() -> dict:
    now_on = on()
    return {"on": now_on, "default": bool(settings.ceremony_prompter_mode), "changed_at": MODE["at"],
            "by": MODE["by"], **(MODE_ON if now_on else MODE_OFF)}


# ---- the file -----------------------------------------------------------------------------

def path() -> Path | None:
    """Beside CEREMONY_FILE (floor1_ceremony.json -> floor1_ceremony.prompter.json)."""
    from app import event_script

    script = event_script.path()
    return None if script is None else script.with_suffix(".prompter.json")


def doc() -> dict:
    """{"lines": {cue: {...}}, "after_all": {...}} -- {} = no file / unreadable. Cached on the file's stat."""
    target = path()
    if target is None:
        return {}
    try:
        st = target.stat()
    except OSError:
        return {}
    key = (str(target), st.st_mtime_ns, st.st_size)
    held = _STOCK.get("doc")
    if held is not None and held[0] == key:
        return held[1]
    out: dict = {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("format") == FORMAT and isinstance(raw.get("lines"), dict):
            out = {"lines": {str(k): v for k, v in raw["lines"].items() if isinstance(v, dict)},
                   "after_all": raw.get("after_all") if isinstance(raw.get("after_all"), dict) else None}
    except (OSError, ValueError):
        logger.exception("ceremony prompter: the prompter file")
    _STOCK["doc"] = (key, out)
    return out


def rows() -> dict:
    return doc().get("lines") or {}


# ---- the questions ----------------------------------------------------------------------------

def questions_of(every: list[dict], lines: dict) -> list[dict]:
    """Pure. `every` = ceremony_follow._all_host_cues() ([{n, i, cue, state, behind}], in order) -> the MC's questions:
    the same minus the file's `skip` ones, each with its number `no` (1..N, the shared page's numbers)."""
    out = []
    for d in every:
        if (lines.get(d["cue"]) or {}).get("skip"):
            continue
        out.append({**d, "no": len(out) + 1})
    return out


def ahead_of(qs: list[dict]) -> list[dict]:
    """Pure. The questions not taken yet and not behind the order's last step, in order -- after the one his words played
    that never got heard to the end (review 27 Nov: the red stop cut her answer; its mark is `failed`, and the order had
    moved past it at the press -- so the asked-again question was "not the next", where the mode off replays it). That
    one is NEXT again until it plays through, and only while no question was taken after it (`at`: its mark's time):
    he moved on = he let it go."""
    rest = [d for d in qs if not d.get("behind") and d.get("state") not in ("done", "skipped", "running")]
    newest = max((float(d.get("at") or 0.0) for d in qs if d.get("state") in ("done", "running")), default=0.0)
    cut = [d for d in qs if d.get("behind") and d.get("state") == "failed" and float(d.get("at") or 0.0) >= newest]
    return sorted(cut, key=lambda d: float(d.get("at") or 0.0))[-1:] + rest


def questions() -> list[dict]:
    from app import ceremony_follow, event_order

    marks = event_order.STATE.get("marks") or {}
    every = [{**d, "at": (marks.get(event_order._key(d["n"], d["i"])) or {}).get("at")}
             for d in ceremony_follow._all_host_cues()]
    return questions_of(every, rows())


def allowed() -> list[str]:
    """The cues the mode lets his words play: NEXT and THEN of the prompter."""
    return [d["cue"] for d in ahead_of(questions())[:ALLOWED]]


# ---- the decision's hooks (app/ceremony_follow.py) --------------------------------------------

def _spend(stamp) -> None:
    """His words are used up as by a line just played (ceremony_follow `_already`): nothing more is decided on them, his
    next question calls her again, and her live reply to them is dropped."""
    from app import ceremony_follow as fol

    state = fol.STATE
    state["spent"] = max(state["utt"]) if state["utt"] else state["spent"]
    state["utt"] = {}
    state["call_spent"] = stamp
    state["may_answer"] = False
    state["dropped"] = True


def holds(cand: dict, res: dict | None, stamp) -> bool:
    """The decision picked `cand` to play by his words. True = the mode holds it: not NEXT or THEN on his screen --
    nothing plays, she stays silent (staff can press it). Off = False, always first. Never raises (a broken check plays
    as before)."""
    if not on():
        return False
    try:
        allow = allowed()
        cue = cand.get("cue")
        if cue in allow:
            return False
        from app import ceremony_follow as fol

        _spend(stamp)
        fol.STATE["last_eval"] = {"at": time.time(), "verdict": "not_next", "why_th": NOT_NEXT_TH, "cue": cue,
                                  "cover": (res or {}).get("cover"), "second": (res or {}).get("second"), "spoke": True}
        turnlog.record("ceremony_follow", action="eval", verdict="not_next", cue=cue, by=(res or {}).get("by"),
                       next=allow[0] if allow else None)
        return True
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony prompter: holding a line")
        return False


def silent(stamp) -> None:
    """He called her and asked something no line answers: in the mode she does not answer live."""
    from app import ceremony_follow as fol

    _spend(stamp)
    fol.STATE["may_at"] = time.monotonic()
    fol.STATE["last_eval"] = {"at": time.time(), "verdict": "off_script_silent", "why_th": SILENT_TH, "cue": None,
                              "cover": None, "second": None, "spoke": True}
    turnlog.record("ceremony_follow", action="off_script_silent")


# ---- the page's state ---------------------------------------------------------------------------

def _q(d: dict | None, lines: dict, host: dict) -> dict | None:
    if d is None:
        return None
    row = lines.get(d["cue"]) or {}
    say = row.get("say") if isinstance(row.get("say"), str) and row["say"].strip() else None
    if say is None:
        say = (host.get(d["cue"]) or {}).get("host_en") or d["cue"]   # (a host cue the file does not know: his line)
    return {"cue": d["cue"], "no": d.get("no"), "topic_en": row.get("topic_en") or d["cue"], "say": say,
            "hint_th": row.get("hint_th"), "note_en": row.get("note_en"), "no_name": row.get("no_name") is True}


def topic_of(cue: str | None, lines: dict | None = None) -> str | None:
    """What a line of hers is about: its own `topic_en`, else the question before it in the order (a continuation, a
    joke's punchline, a staff line after the lights). Never raises."""
    if not cue:
        return None
    try:
        lines = rows() if lines is None else lines
        own = (lines.get(cue) or {}).get("topic_en")
        if own:
            return own
        if str(cue).startswith("x_"):
            return "An extra answer"
        from app import event_order

        scenes = event_order._scenes() or []
        cues = [st.get("cue") for sc in scenes for st in sc["steps"] if st.get("do") == "cue" and st.get("cue")]
        if cue not in cues:
            return None
        for before in reversed(cues[:cues.index(cue)]):
            topic = (lines.get(before) or {}).get("topic_en")
            if topic:
                return topic
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony prompter: a line's topic")
    return None


def _speaking_cue() -> str | None:
    """The line of hers being said or still heard now (event_cues), None = none."""
    from app import event_cues

    runs = [r for r in list(event_cues.STATE.get("runs", {}).values())
            if r.get("phase") in ("waiting", "speaking") and not r.get("ended")]
    if runs:
        return max(runs, key=lambda r: r.get("seq") or 0).get("id")
    if event_cues.line_audible():
        said = event_cues.STATE.get("said") or {}
        log = event_cues.STATE.get("said_log") or []
        return said.get("id") or (log[-1].get("id") if log else None) or "?"
    return None


def _film() -> dict | None:
    """The film on the hall screen (event_clips: scene 7's technology video), None = none."""
    from app import event_clips

    st = event_clips.STATE
    if st.get("phase") not in ("opening", "asked", "playing"):
        return None
    left = None
    if st.get("phase") == "playing" and st.get("at") is not None and st.get("duration"):
        left = max(0, int(round(float(st["duration"]) - (time.monotonic() - float(st["at"])))))
    title = None
    try:
        title = ((event_clips._doc().get("clips") or {}).get(st.get("clip")) or {}).get("title_th")
    except Exception:                                    # noqa: BLE001 -- the film plays either way
        pass
    return {"left_s": left, "title_th": title, "starting": st.get("phase") != "playing"}


def _now(fol, lines: dict, nxt: dict | None) -> dict:
    """What Emma is doing, for the NOW line: a kind, an English line for the MC, a Thai line for staff."""
    from app import ceremony

    def _row(kind, en, th, **more):
        return {"kind": kind, "en": en, "th": th, **more}

    if not settings.ceremony_follow_host:
        return _row("off", "Card 2 is off on this machine", "เครื่องนี้ไม่ได้เปิดโหมดการ์ด 2 (CEREMONY_FOLLOW_HOST)")
    if not fol.active():
        if fol.STATE.get("on") and fol.STATE.get("lost_at") is not None:
            return _row("off", "Reconnecting to Emma…", "สายพิธีหาย — รอต่อใหม่")
        return _row("off", "Card 2 has not started", "ยังไม่ได้เริ่มการ์ด 2 (คุยสดกับคุณมิกิ)")
    if fol.STATE.get("paused"):
        return _row("paused", "Paused — wait for the team", fol.PAUSED_TH.get(fol.STATE["paused"], "พักโหมดสด"))
    film = _film()
    if film is not None:
        return _row("film", "Film playing — wait for it to end" if not film["starting"] else "The film is starting",
                    "วิดีโอกำลังเล่น%s — Emma ไม่ตอบจนวิดีโอจบ" % (": %s" % film["title_th"] if film["title_th"] else ""),
                    left_s=film["left_s"])
    fire = fol.STATE.get("last_fire") or {}
    speaking = _speaking_cue()
    if speaking is not None:
        topic = topic_of(speaking, lines)
        # (his words played it: the tick -- not a staff press, which goes round follow)
        heard = bool(fire.get("ok") and fire.get("by") == "host" and fire.get("cue") == speaking
                     and time.time() - float(fire.get("at") or 0) < HEARD_SHOW_S)
        return _row("speaking", "Emma is answering" + (": %s" % topic if topic else ""),
                    "Emma กำลังพูดบท" + (" (%s)" % topic if topic else "") + " — รอให้จบก่อนถามข้อต่อไป",
                    topic_en=topic, heard=heard)
    if (fol.STATE.get("joke") or {}).get("state") == "pressing" or ((_order_chain() or {}).get("state") == "waiting"):
        return _row("speaking", "Emma's joke", "มุกของ Emma กำลังตามมา", topic_en=None, heard=False)
    gate = fol._gate_why()
    if gate == "answering":
        return _row("answering", "Emma is answering", "Emma กำลังตอบสด")
    if gate in ("moving", "opening"):
        return _row("moving", "Emma is moving", "หุ่นกำลังเดินหรือทำท่า")
    if nxt is None:
        # (the order goes on to card 3's walk -- a staff step: the NEXT area says what comes, this says he is done)
        return _row("end", "All questions done", "คำถามของการ์ด 2 ครบแล้ว — ต่อด้วยการ์ด 3 (ทีมงานกด)")
    ptr = fol.pointer()
    if ptr.get("kind") in ("gate", "manual", "running") and not ptr.get("cands"):
        # (a step in front of every question: a venue device, a walk -- staff's. A continuation the server could not
        # play turns "manual" WITH questions behind it: those can still be asked, so that is no reason to wait)
        return _row("staff", "One moment — the team's step", "ขั้นของทีมงาน: %s" % (ptr.get("label") or "-"))
    quiet = fol.STATE.get("quiet_since")
    if ptr.get("kind") == "continues" and quiet is not None and time.monotonic() - quiet < CONTINUES_SHOW_S:
        # (her next line comes by itself a moment after the last one -- shown only for that moment: one that never
        # comes must not hold the MC)
        return _row("speaking", "Emma goes on by herself", "Emma พูดต่อเองหลังบทก่อน — รอสักครู่",
                    topic_en=topic_of(ptr.get("cue"), lines), heard=False)
    if fol.STATE.get("press_wait") is not None:
        ev = fol.STATE.get("last_eval") or {}
        topic = topic_of(ev.get("cue"), lines) if ev.get("verdict") == "match" else None
        return _row("heard", "Heard you — Emma will answer", "ได้ยินแล้ว — Emma กำลังจะตอบ", topic_en=topic, heard=True)
    ev = fol.STATE.get("last_eval") or {}
    recent = ev.get("at") is not None and time.time() - float(ev["at"]) < NOT_NEXT_SHOW_S
    fired_since = fire.get("at") is not None and ev.get("at") is not None and fire["at"] >= ev["at"]
    if recent and not fired_since and ev.get("verdict") == "not_next":
        return _row("not_next", "That is not the next question", NOT_NEXT_TH)
    if recent and not fired_since and ev.get("verdict") == "off_script_silent":
        return _row("not_next", "Off the script — Emma stays silent", SILENT_TH)
    live = None
    try:
        live = ceremony._adhoc_live(time.time())
    except Exception:                                    # noqa: BLE001
        pass
    if live is None:
        return _row("waiting", "One moment…", "ช่องฟังยังไม่เปิด — รอสักครู่")
    if (lines.get(nxt["cue"]) or {}).get("no_name"):
        return _row("listening", "Listening — answer Emma", "Emma ฟังอยู่ — ตอบคำถามของเธอได้เลย (ไม่ต้องเรียกชื่อ)")
    return _row("listening", "Listening — ask the next question", "Emma ฟังอยู่ — ถามข้อถัดไปได้เลย")


def _order_chain() -> dict | None:
    from app import event_order

    return event_order.STATE.get("chain")


#: What steps between a question and a line of hers say the line is no longer that question's answer (`answered_cue`):
#: she walked, a card of the day began or ended -- the thank-you after the globe is nobody's answer.
_ANSWER_BREAKS = ("walk", "opening", "follow", "globe", "handoff")


def answered_cue(qs: list[dict], said: dict | None, flat: list[tuple]) -> str | None:
    """Pure. The question card a line she just said belongs to (owner 29 Nov 2026, the prompter's cards view: "Emma just
    said" on the question she answered): its own cue when the line IS the answer, else the question before it in the
    order with only her lines and staff ticks between (a continuation, a joke's punchline, the line after the lights) --
    topic_of's rule, stopped by a walk or a card. `said` = event_cues.just_said(); `flat` = [(n, i, do)] of the order.
    None = no card (an extra line, nothing said)."""
    if not said:
        return None
    mine = {q["cue"] for q in qs}
    if said.get("cue") in mine:
        return said["cue"]
    step = said.get("step")
    if not step:
        return None
    where = {(n, i): k for k, (n, i, _do) in enumerate(flat)}
    at = where.get(tuple(step))
    if at is None:
        return None
    by_place = {(q["n"], q["i"]): q["cue"] for q in qs}
    for k in range(at - 1, -1, -1):
        n, i, do = flat[k]
        if (n, i) in by_place:
            return by_place[(n, i)]
        if do in _ANSWER_BREAKS:
            return None
    return None


def cards_of(qs: list[dict], ahead: list[dict], lines: dict, host: dict, answered: str | None) -> list[dict]:
    """Pure. Every question of his as a card, in order (the prompter's cards view): its words as the prompter shows
    them (`_q`), where it stands -- "next" / "then" (NEXT and THEN of the prompter), "done", "skipped", "running",
    "passed" (the order went past it unasked), "todo" -- and `answered` on the one the line she just said belongs to."""
    nxt = ahead[0]["cue"] if ahead else None
    then = ahead[1]["cue"] if len(ahead) > 1 else None
    out = []
    for d in qs:
        state = d.get("state")
        where = ("next" if d["cue"] == nxt else "then" if d["cue"] == then
                 else state if state in ("done", "skipped", "running") else "passed" if d.get("behind") else "todo")
        out.append({**_q(d, lines, host), "where": where, "again": where == "next" and state == "failed",
                    "answered": d["cue"] == answered})
    return out


def view(cards: bool = False) -> dict:
    """GET /ceremony/prompter/state: slim, built from the script data and the order's marks only. `just_said`: the
    line of hers heard last (event_cues, the one source the staff's cards read too). `cards` (?cards=1, the cards view
    alone) adds `questions`: every question as a card."""
    from app import ceremony_follow as fol
    from app import event_cues

    lines, host = rows(), fol.lines()
    out: dict = {"ok": True, "server_time": time.time(), "enabled": bool(settings.ceremony_follow_host),
                 "mode": mode_view()}
    qs = questions()
    ahead = ahead_of(qs)
    nxt = ahead[0] if ahead else None
    out["next"] = _q(nxt, lines, host)
    out["then"] = _q(ahead[1] if len(ahead) > 1 else None, lines, host)
    out["progress"] = {"no": nxt["no"] if nxt else None, "total": len(qs), "done": len(qs) - len(ahead)}
    out["after_all"] = (doc().get("after_all") or None) if nxt is None else None
    out["follow"] = {"on": bool(fol.active()) if settings.ceremony_follow_host else False,
                     "paused": bool(fol.STATE.get("paused"))}
    out["now"] = _now(fol, lines, nxt)
    alerts = []
    if out["mode"]["on"] and fol.live_first():
        # (CEREMONY_FOLLOW_CUES=false, "live first": no line is ever played by his words there, and the mode closes her live
        # answers too -- nothing at all would answer him)
        alerts.append({"en": "Script-only does nothing in live-first", "th": "โหมดตามบทใช้ไม่ได้ตอน CEREMONY_FOLLOW_CUES=false "
                       "(ตอบสดเป็นหลัก) — Emma จะไม่ตอบอะไรเลย กลับโหมดปกติ"})
    try:
        from app import event_host

        if out["follow"]["on"] and event_host._mic_closed():
            alerts.append({"en": "Emma's mic is off", "th": "ไมค์ปิดอยู่ที่หน้าหุ่น — Emma ไม่ได้ยิน (แตะไมค์ที่จอหุ่น)"})
    except Exception:                                    # noqa: BLE001
        pass
    out["alerts"] = alerts
    said = event_cues.just_said()
    out["just_said"] = said
    if cards:
        from app import event_order

        flat = [(sc["n"], st["i"], st.get("do")) for sc in event_order._scenes() or [] if sc["n"] is not None
                for st in sc["steps"]]
        out["questions"] = cards_of(qs, ahead, lines, host, answered_cue(qs, said, flat))
    return out
