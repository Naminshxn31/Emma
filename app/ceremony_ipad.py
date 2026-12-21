"""Plain names for the boxes of the staff's iPad view (owner 29 Nov 2026).

The iPad view (client/ceremony-control.html ?ipad=1) shows every step of the running order as a box. Seen with
"4.3" and the middle of an English line in each, the owner said "คนทั่วไปไม่รู้ฉากหรอกว่าอยู่ไหน ทำให้มันสามารถ
อ่านง่ายแล้วรู้เลยว่าช่องนี้คืออะไร": a box says in plain Thai WHAT it is ("ปิดไฟเรียบร้อยแล้ว", "เชิญชมวิดีโอ The
Story"). The names live in "<ceremony file stem>.ipad.json" beside the ceremony file (data/ceremony/
floor1_ceremony.ipad.json), one per line of hers by its cue id -- the page names no cue (its rule), the server hands
it the names. Staff-facing only: never spoken, never on a guest's screen, so no signature; still, the file is read
strictly: a name is short text, nothing else, and a bad file is no names (the page falls back to the line itself).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

logger = logging.getLogger("condo_voice.ceremony_ipad")

#: A box holds two short lines: a longer name is a sentence, not a name (refused, the line's own words show)
MAX_LABEL = 40
_ID = re.compile(r"[a-z][a-z0-9_]{1,47}")
_cache: dict = {"key": None, "labels": {}}


def path() -> Path | None:
    """The names file beside the ceremony file; None when there is no ceremony file (conftest, a machine without one)."""
    from app import event_script

    base = event_script.path()
    return None if base is None else base.with_name(base.stem + ".ipad.json")


def _read(target: Path) -> dict[str, str]:
    doc = json.loads(target.read_text(encoding="utf-8"))
    raw = doc.get("labels") if isinstance(doc, dict) else None
    if not isinstance(raw, dict):
        return {}
    out = {}
    for cue, name in raw.items():
        if not (isinstance(cue, str) and _ID.fullmatch(cue) and isinstance(name, str)):
            continue
        name = " ".join(name.split())
        if 0 < len(name) <= MAX_LABEL and "<" not in name and ">" not in name:
            out[cue] = name
    return out


#: Khun Miki's line on a box: a question of his is a sentence, a topic a few words
MAX_SAY, MAX_TOPIC = 200, 60


def host_lines() -> dict[str, dict]:
    """{cue id: {"say", "topic"}} -- Khun Miki's own line before each line of hers, in English with its [highlighted]
    words, from the prompter file (app/ceremony_prompter.py `rows`: the words his iPad shows him). The staff's iPad boxes
    show it (owner 30 Nov 2026: "หน้าการ์ดขอเป็นภาษาอังกฤษ แล้วก็ให้ไฮไลท์คำด้วย จะได้รู้ว่า ... มิกิพูดไหม" -- staff press a
    box when they hear him say its words). Strict like `labels`; {} on any problem, never raises."""
    try:
        from app import ceremony_prompter

        out = {}
        for cue, row in (ceremony_prompter.rows() or {}).items():
            if not (isinstance(cue, str) and _ID.fullmatch(cue) and isinstance(row, dict)):
                continue
            say, topic = row.get("say"), row.get("topic_en")
            if not isinstance(say, str):
                continue
            say = " ".join(say.split())
            topic = " ".join(topic.split()) if isinstance(topic, str) else ""
            if not (0 < len(say) <= MAX_SAY) or len(topic) > MAX_TOPIC or any(c in say + topic for c in "<>"):
                continue
            out[cue] = {"say": say, "topic": topic}
        return out
    except Exception:                                    # noqa: BLE001 -- the boxes show her lines instead
        logger.exception("ceremony ipad: Khun Miki's lines")
        return {}


def labels() -> dict[str, str]:
    """{cue id: plain Thai name} -- cached on the file's stat. {} = no file, unreadable or wrong: never raises."""
    try:
        target = path()
        if target is None or not target.is_file():
            _cache.update(key=None, labels={})
            return {}
        st = target.stat()
        key = (str(target), st.st_mtime_ns, st.st_size)
        if _cache["key"] != key:
            # the file as it is now, read once: a broken one is remembered as "no names" until it changes (review 30 Nov:
            # clearing the cache logged a traceback on every poll, a second per iPad)
            _cache.update(key=key, labels={})
            try:
                _cache["labels"] = _read(target)
            except Exception as exc:                     # noqa: BLE001 -- the page falls back to the line's own words
                logger.warning("ceremony ipad: %s unreadable (%s) -- the boxes show the lines themselves",
                               target.name, type(exc).__name__)
        return dict(_cache["labels"])
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony ipad: the box names")
        return {}
